"""FIFO lots and disposals in raw token units and lamports."""

from collections import deque
from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Lot:
    amount: int
    cost_lamports: int | None
    acquired_at: int | None
    signature: str | None


@dataclass(frozen=True, slots=True)
class Disposal:
    signature: str
    amount: int
    cost_lamports: int | None
    proceeds_lamports: int | None
    pnl_lamports: int | None
    held_seconds: int | None


@dataclass(slots=True)
class Position:
    lots: deque[Lot] = field(default_factory=deque)
    sales: list[Disposal] = field(default_factory=list)
    _amount: int = field(default=0, init=False)

    @property
    def amount(self) -> int:
        return self._amount

    def acquire(self, lot: Lot, *, opening: bool = False) -> None:
        if lot.amount <= 0 or (lot.cost_lamports is not None and lot.cost_lamports < 0):
            raise ValueError("Invalid acquisition lot")
        if opening:
            self.lots.appendleft(lot)
        else:
            self.lots.append(lot)
        self._amount += lot.amount

    def reset_basis(self, amount: int) -> None:
        self.lots.clear()
        self._amount = 0
        if amount:
            self.acquire(Lot(amount, None, None, None))

    def dispose(
        self,
        amount: int,
        *,
        sale: bool = False,
        proceeds: int | None = None,
        timestamp: int | None = None,
        signature: str,
    ) -> int | None:
        if not 0 < amount <= self.amount:
            raise ValueError("Disposal exceeds available token units")
        self._amount -= amount
        remaining = amount
        total_cost: int | None = 0
        while remaining:
            lot = self.lots.popleft()
            taken = min(remaining, lot.amount)
            cost = _share(lot.cost_lamports, taken, lot.amount)
            total_cost = None if total_cost is None or cost is None else total_cost + cost
            received = _share(proceeds, taken, remaining)
            if sale:
                self.sales.append(Disposal(
                    signature, taken, cost, received,
                    None if cost is None or received is None else received - cost,
                    None if lot.acquired_at is None or timestamp is None else max(0, timestamp - lot.acquired_at),
                ))
            remaining -= taken
            proceeds = _remainder(proceeds, received)
            if taken < lot.amount:
                self.lots.appendleft(Lot(
                    lot.amount - taken, _remainder(lot.cost_lamports, cost), lot.acquired_at, lot.signature,
                ))
        return total_cost


def _share(total: int | None, part: int, whole: int) -> int | None:
    return None if total is None else total * part // whole


def _remainder(total: int | None, used: int | None) -> int | None:
    return None if total is None or used is None else total - used
