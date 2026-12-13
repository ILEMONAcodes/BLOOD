"""Reconcile decoded swaps with observed wallet token balances."""

from collections import defaultdict
from dataclasses import dataclass, field

from mi.decode.pump import (
    DecodedSwap,
    DecodedTokenBurn,
    DecodeError,
    decode_transaction,
)
from mi.decode.pump_layouts import COMPUTE_BUDGET, PUMP, WRAPPED_SOL
from mi.wallets.fifo import Disposal, Lot, Position

TokenAccount = tuple[str, str]


class AccountingEvidenceError(ValueError):
    """Transaction evidence cannot safely determine wallet amounts."""


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise AccountingEvidenceError("Expected an RPC object")
    return value


def _array(value: object) -> list[object]:
    if not isinstance(value, list):
        raise AccountingEvidenceError("Expected an RPC array")
    return value


def _uint(value: object) -> int:
    if type(value) is not int or not 0 <= value < 2**64:
        raise AccountingEvidenceError("Expected an unsigned base-unit amount")
    return value


def _keys(message: dict[str, object], meta: dict[str, object]) -> list[str]:
    keys = list(_array(message.get("accountKeys")))
    if meta.get("loadedAddresses") is not None:
        loaded = _object(meta["loadedAddresses"])
        keys.extend(_array(loaded.get("writable")))
        keys.extend(_array(loaded.get("readonly")))
    if not keys or not all(isinstance(key, str) for key in keys) or len(set(keys)) != len(keys):
        raise AccountingEvidenceError("Wallet account keys are invalid")
    return [key for key in keys if isinstance(key, str)]


def _token_balances(value: object, keys: list[str], wallet: str) -> dict[TokenAccount, int]:
    balances: dict[TokenAccount, int] = {}
    seen: set[int] = set()
    for item in _array(value):
        row = _object(item)
        index = _uint(row.get("accountIndex"))
        owner = row.get("owner")
        mint = row.get("mint")
        if index >= len(keys) or index in seen or not isinstance(owner, str) or not isinstance(mint, str):
            raise AccountingEvidenceError("Token balance ownership or account identity is missing")
        seen.add(index)
        if owner != wallet or mint == WRAPPED_SOL:
            continue
        amount = _object(row.get("uiTokenAmount")).get("amount")
        if not isinstance(amount, str) or not (1 <= len(amount) <= 20 and amount.isascii() and amount.isdecimal()):
            raise AccountingEvidenceError("Invalid raw token amount")
        balances[keys[index], mint] = _uint(int(amount))
    return balances


def _quote(
    swap: DecodedSwap,
    keys: list[str],
    message: dict[str, object],
    meta: dict[str, object],
    fee: int,
) -> int | None:
    if swap.routing_fee_lamports is None:
        return None
    if swap.wallet_quote_transfer is not None:
        fee_adjusted = swap.wallet_quote_transfer + (
            swap.routing_fee_lamports if swap.side == "buy" else -swap.routing_fee_lamports
        )
        return fee_adjusted if fee_adjusted > 0 else None
    if swap.program != PUMP or swap.side != "sell" or swap.location.inner_index is not None:
        return None
    # Isolate a direct curve sale. Other instructions may move SOL, reclaim rent, or pay tips.
    for index, item in enumerate(_array(message.get("instructions"))):
        program_index = _uint(_object(item).get("programIdIndex"))
        if index != swap.location.instruction_index and (
            program_index >= len(keys) or keys[program_index] != COMPUTE_BUDGET
        ):
            return None
    index = keys.index(swap.wallet)
    before = _array(meta.get("preBalances"))
    after = _array(meta.get("postBalances"))
    if len(before) != len(keys) or len(after) != len(keys):
        return None
    gross_credit = _uint(after[index]) - _uint(before[index]) + fee
    return gross_credit if 0 < gross_credit <= swap.quote_amount else None


@dataclass(frozen=True, slots=True)
class ClosedTrade:
    timestamp: int | None
    lots: tuple[Disposal, ...]


@dataclass(frozen=True, slots=True)
class NetworkExpense:
    timestamp: int | None
    lamports: int


@dataclass(frozen=True, slots=True)
class TokenBurn:
    signature: str
    timestamp: int | None
    amount: int
    cost_lamports: int | None


@dataclass(slots=True)
class WalletLedger:
    address: str
    positions: dict[str, Position] = field(default_factory=dict)
    issues: list[tuple[str, str]] = field(default_factory=list)
    network_fees_lamports: int = 0
    unallocated_network_fees_lamports: int = 0
    observed_at: int | None = None
    latest_transaction_at: int | None = None
    missing_transaction_time: bool = False
    trade_activity: set[int] = field(default_factory=set)
    performance: list[ClosedTrade | NetworkExpense | TokenBurn] = field(default_factory=list)
    burns: dict[str, list[TokenBurn]] = field(default_factory=dict)
    _accounts: dict[TokenAccount, int] = field(default_factory=dict, init=False)
    _seen: set[str] = field(default_factory=set, init=False)

    @property
    def reconciled_in_window(self) -> bool:
        burns_priced = all(burn.cost_lamports is not None for burns in self.burns.values() for burn in burns)
        return not self.issues and burns_priced and all(
            all(lot.cost_lamports is not None for lot in position.lots)
            and all(sale.pnl_lamports is not None for sale in position.sales)
            for position in self.positions.values()
        )

    def _record_expense(self, fee: int, timestamp: int | None) -> None:
        self.unallocated_network_fees_lamports += fee
        if fee:
            self.performance.append(NetworkExpense(timestamp, fee))

    def apply(self, signature: str, payload: dict[str, object]) -> None:
        if signature in self._seen:
            return
        self._seen.add(signature)
        raw_time = payload.get("blockTime")
        timestamp = raw_time if type(raw_time) is int and 0 <= raw_time <= 253_402_300_799 else None
        self.observed_at = timestamp
        if timestamp is None:
            self.missing_transaction_time = True
        elif self.latest_transaction_at is None or timestamp > self.latest_transaction_at:
            self.latest_transaction_at = timestamp
        fee = 0
        try:
            meta = _object(payload.get("meta"))
            transaction = _object(payload.get("transaction"))
            message = _object(transaction.get("message"))
            keys = _keys(message, meta)
            if _array(transaction.get("signatures"))[:1] != [signature] or self.address not in keys or "err" not in meta:
                raise AccountingEvidenceError("Transaction identity, wallet, or status is missing")
            fee = _uint(meta.get("fee")) if keys[0] == self.address else 0
            self.network_fees_lamports += fee
            if meta["err"] is not None:
                self._record_expense(fee, timestamp)
                return
            before = _token_balances(meta.get("preTokenBalances"), keys, self.address)
            after = _token_balances(meta.get("postTokenBalances"), keys, self.address)
            decoded = decode_transaction(payload)
            swaps = [swap for swap in decoded.swaps if swap.wallet == self.address]
            quotes = [_quote(swap, keys, message, meta, fee) for swap in swaps]
        except (AccountingEvidenceError, DecodeError) as error:
            self._record_expense(fee, timestamp)
            self.issues.append((signature, str(error)))
            for position in self.positions.values():
                position.reset_basis(position.amount)
            return
        if decoded.issues:
            self.issues.append((signature, "Unresolved Pump instruction"))
        self._apply_balances(signature, timestamp, before, after, swaps, quotes, fee, decoded.burns, bool(decoded.issues))

    def _apply_balances(
        self,
        signature: str,
        timestamp: int | None,
        before: dict[TokenAccount, int],
        after: dict[TokenAccount, int],
        swaps: list[DecodedSwap],
        quotes: list[int | None],
        fee: int,
        token_burns: tuple[DecodedTokenBurn, ...],
        unresolved: bool,
    ) -> None:
        changes: dict[str, int] = defaultdict(int)
        opening: dict[str, int] = defaultdict(int)
        corrections: dict[str, int] = defaultdict(int)
        burned_by_account: dict[TokenAccount, int] = defaultdict(int)
        for decoded_burn in token_burns:
            burned_by_account[decoded_burn.account, decoded_burn.mint] += decoded_burn.amount
        unexplained_mints: set[str] = set()
        for account in sorted(before.keys() | after.keys()):
            mint = account[1]
            old, new = before.get(account, 0), after.get(account, 0)
            known = self._accounts.get(account)
            if known is None:
                opening[mint] += old
            elif known != old:
                corrections[mint] += old - known
            self._accounts[account] = new
            changes[mint] += new - old
            if old - new != burned_by_account.get(account, 0):
                unexplained_mints.add(mint)

        for mint in changes:
            position = self.positions.setdefault(mint, Position())
            if mint in corrections:
                position.reset_basis(position.amount + opening[mint] + corrections[mint])
                self.issues.append((signature, f"Balance gap for mint {mint}"))
            elif opening[mint]:
                position.acquire(Lot(opening[mint], None, None, None), opening=True)

        trades: dict[str, list[tuple[DecodedSwap, int | None]]] = defaultdict(list)
        for swap, quote in zip(swaps, quotes, strict=True):
            trades[swap.mint].append((swap, quote))

        trusted: set[str] = set()
        for mint, events in trades.items():
            if not unresolved and _fits_balance(self.positions.get(mint), events, changes.get(mint, 0)):
                trusted.add(mint)
            else:
                self.issues.append((signature, f"Swap and wallet token balances do not reconcile for mint {mint}"))

        fully_priced = (
            len(trusted) == len(trades) and all(quote is not None for quote in quotes)
            and all(not delta or mint in trusted for mint, delta in changes.items())
        )
        allocated = fee if fully_priced and swaps else 0
        closed: dict[int, ClosedTrade] = {}
        execution_order = {id(swap): index for index, swap in enumerate(swaps)}
        for mint in sorted(changes.keys() | trades.keys()):
            if mint in trusted:
                position = self.positions[mint]
                for swap, quote in trades[mint]:
                    event_fee = allocated // len(swaps) if allocated else 0
                    # The remainder goes to the final decoded swap to conserve lamports.
                    if allocated and swap is swaps[-1]:
                        event_fee += allocated % len(swaps)
                    amount = swap.wallet_base_transfer
                    if quote is None:
                        self.issues.append((signature, f"Wallet SOL amount unavailable for mint {mint}"))
                    elif timestamp is not None:
                        self.trade_activity.add(timestamp)
                    if swap.side == "buy":
                        position.acquire(Lot(amount, None if quote is None else quote + event_fee, timestamp, signature))
                    else:
                        previous_sales = len(position.sales)
                        position.dispose(
                            amount, sale=True, proceeds=None if quote is None else quote - event_fee,
                            timestamp=timestamp, signature=signature,
                        )
                        closed[execution_order[id(swap)]] = ClosedTrade(timestamp, tuple(position.sales[previous_sales:]))
                continue
            delta = changes.get(mint, 0)
            if delta > 0:
                self.positions[mint].acquire(Lot(delta, None, timestamp, signature))
            elif delta < 0:
                cost = self.positions[mint].dispose(-delta, signature=signature)
                if mint not in trades and mint not in unexplained_mints and not unresolved:
                    burn = TokenBurn(signature, timestamp, -delta, cost)
                    self.burns.setdefault(mint, []).append(burn)
                    self.performance.append(burn)
                    continue
            if delta and mint not in trades:
                self.issues.append((signature, f"Token movement without verified swap for mint {mint}"))
        self.performance.extend(closed[index] for index in sorted(closed))
        self._record_expense(fee - allocated, timestamp)


def _fits_balance(position: Position | None, events: list[tuple[DecodedSwap, int | None]], delta: int) -> bool:
    if position is None:
        return False
    quantity = opening = position.amount
    for swap, _ in events:
        quantity += swap.wallet_base_transfer if swap.side == "buy" else -swap.wallet_base_transfer
        if quantity < 0:
            return False
    return quantity == opening + delta


@dataclass(frozen=True, slots=True)
class ObservedWalletActivity:
    swap: DecodedSwap
    kind: str
    quote_lamports: int | None
    reason: str | None = None


def inspect_wallet_activity(
    payload: dict[str, object], address: str, swaps: list[DecodedSwap],
) -> tuple[list[ObservedWalletActivity], list[str]]:
    """Classify verified swaps against the wallet token accounts in this transaction."""
    try:
        meta = _object(payload.get("meta"))
        message = _object(_object(payload.get("transaction")).get("message"))
        keys = _keys(message, meta)
        if meta.get("err") is not None:
            return [], []
        before = _token_balances(meta.get("preTokenBalances"), keys, address)
        after = _token_balances(meta.get("postTokenBalances"), keys, address)
        fee = _uint(meta.get("fee")) if keys[0] == address else 0
    except AccountingEvidenceError as error:
        return [ObservedWalletActivity(swap, "unusual", None, str(error)) for swap in swaps], [str(error)]

    opening: dict[str, int] = defaultdict(int)
    closing: dict[str, int] = defaultdict(int)
    for (_, mint), amount in before.items():
        opening[mint] += amount
    for (_, mint), amount in after.items():
        closing[mint] += amount

    observed_mints = opening.keys() | closing.keys()
    trades: dict[str, list[DecodedSwap]] = defaultdict(list)
    for swap in swaps:
        trades[swap.mint].append(swap)
    observed: list[ObservedWalletActivity] = []
    issues: list[str] = []
    for mint in sorted(opening.keys() | closing.keys() | trades.keys()):
        amount = opening[mint]
        movements: list[ObservedWalletActivity] = []
        for swap in trades[mint]:
            if swap.side == "buy":
                kind = "add" if amount > 0 else "buy"
                amount += swap.wallet_base_transfer
            else:
                amount -= swap.wallet_base_transfer
                kind = "partial_exit" if amount > 0 else "exit_observed_accounts"
            try:
                quote = _quote(swap, keys, message, meta, fee)
            except AccountingEvidenceError:
                quote = None
            movements.append(ObservedWalletActivity(
                swap, kind, quote, None if quote is not None else "Wallet SOL amount unavailable",
            ))
            if amount < 0:
                break
        if amount < 0 or amount != closing[mint] or mint not in observed_mints:
            reason = f"Wallet token movement for {mint} does not reconcile with verified swaps"
            issues.append(reason)
            observed.extend(ObservedWalletActivity(swap, "unusual", None, reason) for swap in trades[mint])
        else:
            observed.extend(movements)
    return observed, issues
