"""Teste de carga do Banco Ledger: rajadas de requisições com conferência de integridade.

Cenários:
  contention   N débitos simultâneos na MESMA conta: o saldo nunca pode ficar negativo.
  idempotency  N envios com a MESMA Idempotency-Key: deve existir exatamente um lançamento.
  mixed        Créditos, débitos e leituras em várias contas: o saldo final de cada conta
               precisa bater com a soma dos lançamentos aceitos (201).

Uso (a partir da raiz do projeto, com a stack no ar):
  python scripts/load_test.py --requests 1000 --concurrency 100

Só depende de httpx (já instalado com `pip install -e ".[dev]"`).
"""

import argparse
import asyncio
import os
import random
import sys
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

AMOUNT_CENTS = 100


@dataclass
class Report:
    name: str
    statuses: Counter[int] = field(default_factory=Counter)
    latencies: list[float] = field(default_factory=list)
    elapsed: float = 0.0
    checks: list[tuple[str, bool, str]] = field(default_factory=list)

    def check(self, label: str, ok: bool, detail: str = "") -> None:
        self.checks.append((label, ok, detail))

    @property
    def failed(self) -> bool:
        server_errors = sum(n for code, n in self.statuses.items() if code == 0 or code >= 500)
        return server_errors > 0 or any(not ok for _, ok, _ in self.checks)


class Client:
    def __init__(self, http: httpx.AsyncClient, concurrency: int) -> None:
        self._http = http
        self._sem = asyncio.Semaphore(concurrency)
        self.report = Report("")

    async def call(self, method: str, path: str, **kwargs: object) -> httpx.Response | None:
        """Requisição medida (entra nas estatísticas). Retorna None em falha de rede/timeout."""
        async with self._sem:
            start = time.perf_counter()
            try:
                response = await self._http.request(method, path, **kwargs)  # type: ignore[arg-type]
            except httpx.HTTPError:
                self.report.statuses[0] += 1
                return None
            self.report.latencies.append(time.perf_counter() - start)
            self.report.statuses[response.status_code] += 1
            return response

    async def setup(self, method: str, path: str, **kwargs: object) -> dict[str, object]:
        """Requisição de preparação/conferência (fora das estatísticas).

        Se o rate limit responder 429, espera o Retry-After e tenta de novo (até 3 vezes).
        """
        for attempt in range(1, 4):
            response = await self._http.request(method, path, **kwargs)  # type: ignore[arg-type]
            if response.status_code != 429 or attempt == 3:
                break
            wait = min(int(response.headers.get("Retry-After", "5")), 65)
            print(f"  (rate limit ativo; aguardando {wait}s para continuar a conferência...)")
            await asyncio.sleep(wait)
        if response.status_code >= 300:
            hint = " (aumente RATE_LIMIT_REQUESTS)" if response.status_code == 429 else ""
            raise SystemExit(f"Falha: {method} {path} -> {response.status_code}{hint}")
        body: dict[str, object] = response.json()
        return body

    async def new_account(self, name: str, initial_cents: int) -> str:
        account = await self.setup("POST", "/accounts", json={"customer_name": name})
        account_id = str(account["id"])
        if initial_cents:
            await self.setup(
                "POST",
                f"/accounts/{account_id}/entries",
                json={"entry_type": "CREDIT", "amount_cents": initial_cents},
                headers={"Idempotency-Key": f"seed-{uuid.uuid4()}"},
            )
        return account_id

    async def balance(self, account_id: str) -> int:
        body = await self.setup("GET", f"/accounts/{account_id}/balance")
        return int(str(body["balance_cents"]))

    async def entries_total(self, account_id: str) -> int:
        body = await self.setup("GET", f"/accounts/{account_id}/entries?limit=1")
        return int(str(body["total"]))


def _debit(account_id: str, key: str) -> dict[str, object]:
    return {
        "url": f"/accounts/{account_id}/entries",
        "json": {"entry_type": "DEBIT", "amount_cents": AMOUNT_CENTS},
        "headers": {"Idempotency-Key": key},
    }


async def _burst(report: Report, jobs: list[Awaitable[object]]) -> None:
    start = time.perf_counter()
    await asyncio.gather(*jobs)
    report.elapsed = time.perf_counter() - start


async def contention(client: Client, n: int) -> Report:
    """Metade das requisições cabe no saldo; o resto precisa ser recusado com 422."""
    report = client.report = Report("contention — débitos simultâneos na mesma conta")
    initial = (n // 2) * AMOUNT_CENTS
    account_id = await client.new_account("Load contention", initial)

    async def one() -> None:
        kwargs = _debit(account_id, f"c-{uuid.uuid4()}")
        await client.call("POST", str(kwargs.pop("url")), **kwargs)

    await _burst(report, [one() for _ in range(n)])

    accepted = report.statuses[201]
    final = await client.balance(account_id)
    entries = await client.entries_total(account_id)
    clean = set(report.statuses) <= {201, 422}
    report.check("saldo final nunca negativo", final >= 0, f"saldo={final}")
    report.check(
        "saldo = inicial - débitos aceitos",
        final == initial - accepted * AMOUNT_CENTS,
        f"{initial} - {accepted}*{AMOUNT_CENTS} = {initial - accepted * AMOUNT_CENTS}, API={final}",
    )
    report.check("lançamentos = 1 crédito + débitos aceitos", entries == 1 + accepted)
    if clean:
        report.check(
            "exatamente N/2 débitos aceitos (nenhum a mais, nenhum a menos)",
            accepted == n // 2 and report.statuses[422] == n - n // 2,
            f"aceitos={accepted}, recusados={report.statuses[422]}",
        )
    return report


async def idempotency(client: Client, n: int) -> Report:
    """Todas as requisições carregam a mesma chave: só uma pode criar lançamento."""
    report = client.report = Report("idempotency — mesma Idempotency-Key repetida")
    account_id = await client.new_account("Load idempotency", 0)
    key = f"same-{uuid.uuid4()}"
    body = {"entry_type": "CREDIT", "amount_cents": 5000}

    async def one() -> None:
        await client.call(
            "POST",
            f"/accounts/{account_id}/entries",
            json=body,
            headers={"Idempotency-Key": key},
        )

    await _burst(report, [one() for _ in range(n)])

    entries = await client.entries_total(account_id)
    final = await client.balance(account_id)
    report.check("no máximo 1 resposta 201", report.statuses[201] <= 1)
    report.check("exatamente 1 lançamento gravado", entries == 1, f"lançamentos={entries}")
    report.check("saldo = valor de um único crédito", final == 5000, f"saldo={final}")
    return report


async def mixed(client: Client, n: int, accounts: int, seed: int) -> Report:
    """Mistura de escritas e leituras; reconcilia o saldo de cada conta com os 201 recebidos."""
    report = client.report = Report("mixed — créditos, débitos e leituras em várias contas")
    rng = random.Random(seed)
    initial = 1_000 * AMOUNT_CENTS
    ids = [await client.new_account(f"Load mixed {i}", initial) for i in range(accounts)]
    expected = dict.fromkeys(ids, initial)

    async def write(account_id: str, entry_type: str) -> None:
        response = await client.call(
            "POST",
            f"/accounts/{account_id}/entries",
            json={"entry_type": entry_type, "amount_cents": AMOUNT_CENTS},
            headers={"Idempotency-Key": f"m-{uuid.uuid4()}"},
        )
        if response is not None and response.status_code == 201:
            expected[account_id] += AMOUNT_CENTS if entry_type == "CREDIT" else -AMOUNT_CENTS

    jobs: list[Awaitable[object]] = []
    for _ in range(n):
        account_id = rng.choice(ids)
        roll = rng.random()
        if roll < 0.35:
            jobs.append(write(account_id, "CREDIT"))
        elif roll < 0.60:
            jobs.append(write(account_id, "DEBIT"))
        elif roll < 0.85:
            jobs.append(client.call("GET", f"/accounts/{account_id}/balance"))
        else:
            jobs.append(client.call("GET", f"/accounts/{account_id}/entries?limit=20"))

    await _burst(report, jobs)

    for account_id in ids:
        final = await client.balance(account_id)
        report.check(
            f"conta {account_id[:8]}: saldo bate com os lançamentos aceitos",
            final == expected[account_id],
            f"esperado={expected[account_id]}, API={final}",
        )
    return report


def _percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * pct))]


def print_report(report: Report) -> None:
    total = sum(report.statuses.values())
    print(f"\n=== {report.name} ===")
    print(f"requisições: {total} em {report.elapsed:.2f}s ({total / report.elapsed:.0f} req/s)")
    print(
        "status:",
        ", ".join(f"{c or 'erro de rede'}: {n}" for c, n in sorted(report.statuses.items())),
    )
    if report.latencies:
        ms = [v * 1000 for v in report.latencies]
        print(
            f"latência (ms): p50={_percentile(ms, 0.50):.0f}  p95={_percentile(ms, 0.95):.0f}  "
            f"p99={_percentile(ms, 0.99):.0f}  max={max(ms):.0f}"
        )
    if report.statuses[429]:
        print(
            f"AVISO: {report.statuses[429]} respostas 429 (rate limit ativo). Para medir o banco, "
            "suba a API com RATE_LIMIT_REQUESTS maior (veja o README)."
        )
    for label, ok, detail in report.checks:
        print(
            f"  [{'OK' if ok else 'FALHOU'}] {label}"
            + (f" — {detail}" if detail and not ok else "")
        )


async def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--api-key", default=os.getenv("API_KEY", "change-me-local-dev-key"))
    parser.add_argument("--requests", "-n", type=int, default=500, help="requisições por cenário")
    parser.add_argument(
        "--concurrency", "-c", type=int, default=100, help="requisições simultâneas"
    )
    parser.add_argument("--accounts", type=int, default=10, help="contas no cenário mixed")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--scenario",
        choices=["all", "contention", "idempotency", "mixed"],
        default="all",
    )
    args = parser.parse_args()
    if args.requests < 2:
        parser.error("--requests precisa ser >= 2")

    runners: dict[str, Callable[[Client], Awaitable[Report]]] = {
        "contention": lambda c: contention(c, args.requests),
        "idempotency": lambda c: idempotency(c, args.requests),
        "mixed": lambda c: mixed(c, args.requests, args.accounts, args.seed),
    }
    selected = list(runners) if args.scenario == "all" else [args.scenario]

    limits = httpx.Limits(
        max_connections=args.concurrency, max_keepalive_connections=args.concurrency
    )
    async with httpx.AsyncClient(
        base_url=args.base_url,
        headers={"X-API-Key": args.api_key},
        timeout=30.0,
        limits=limits,
    ) as http:
        try:
            ready = await http.get("/ready")
        except httpx.HTTPError as exc:
            print(f"API inacessível em {args.base_url}: {type(exc).__name__}")
            return 2
        if ready.status_code != 200:
            print(f"API não está pronta: /ready -> {ready.status_code}")
            return 2

        failed = False
        for name in selected:
            report = await runners[name](Client(http, args.concurrency))
            print_report(report)
            failed = failed or report.failed

    print("\nRESULTADO:", "FALHOU" if failed else "OK — nenhuma inconsistência encontrada")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
