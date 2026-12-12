"""Build conservative wallet links from finalized transfer and entry evidence."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations

from mi.decode.pump import ChainLocation, DecodedSolTransfer, DecodedSwap

RULE_VERSION = "v1"
_MIN_TRANSFER_LAMPORTS = 10_000_000
_FANOUT_LIMIT = 5
_NEAR_SECONDS = 3
_NEAR_SLOTS = 12


@dataclass(frozen=True, slots=True)
class SharedFunding:
    funder: str
    left: DecodedSolTransfer
    right: DecodedSolTransfer
    operator_reviewed: bool


@dataclass(frozen=True, slots=True)
class TokenOverlap:
    mint: str
    left: ChainLocation
    right: ChainLocation
    near_entry: bool


@dataclass(frozen=True, slots=True)
class WalletLink:
    left: str
    right: str
    direct_transfers: tuple[DecodedSolTransfer, ...]
    shared_funding: tuple[SharedFunding, ...]
    token_overlap: tuple[TokenOverlap, ...]
    linked: bool
    confidence: Decimal


@dataclass(frozen=True, slots=True)
class ClusterResult:
    groups: tuple[tuple[str, ...], ...]
    links: tuple[WalletLink, ...]
    excluded_service_addresses: tuple[str, ...]
    high_fanout_senders: tuple[str, ...]


def _order(location: ChainLocation) -> tuple[int, str, int, int]:
    inner = location.inner_index if location.inner_index is not None else -1
    return location.slot, location.signature, location.instruction_index, inner


def _near(left: ChainLocation, right: ChainLocation) -> bool:
    return left.slot == right.slot or (
        abs(left.slot - right.slot) <= _NEAR_SLOTS
        and left.block_time is not None and right.block_time is not None
        and abs(left.block_time - right.block_time) <= _NEAR_SECONDS
    )


def _groups(addresses: list[str], links: list[WalletLink]) -> tuple[tuple[str, ...], ...]:
    parents = {address: address for address in addresses}

    def root(address: str) -> str:
        while parents[address] != address:
            parents[address] = parents[parents[address]]
            address = parents[address]
        return address

    for link in links:
        if link.linked:
            left, right = sorted((root(link.left), root(link.right)))
            parents[right] = left
    components = defaultdict(list)
    for address in addresses:
        components[root(address)].append(address)
    return tuple(sorted(tuple(members) for members in components.values()))


def independent_confirmations(wallets: set[str], result: ClusterResult) -> int:
    """Count selected wallets once per cluster within the evaluated cohort."""
    covered = {address for group in result.groups for address in group}
    if wallets - covered:
        raise ValueError("Confirmation count requires a clustering evaluation for every selected wallet")
    eligible = wallets - set(result.excluded_service_addresses) - set(result.high_fanout_senders)
    return sum(not eligible.isdisjoint(group) for group in result.groups)


def cluster_wallets(
    addresses: set[str],
    swaps: list[DecodedSwap],
    transfers: list[DecodedSolTransfer],
    *,
    service_addresses: set[str],
    reviewed_funders: set[str],
) -> ClusterResult:
    recipients: dict[str, set[str]] = defaultdict(set)
    for transfer in transfers:
        if transfer.sender != transfer.recipient and transfer.lamports:
            recipients[transfer.sender].add(transfer.recipient)
    high_fanout = {sender for sender, wallets in recipients.items() if len(wallets) >= _FANOUT_LIMIT}
    excluded = service_addresses | high_fanout

    funding: dict[str, dict[str, DecodedSolTransfer]] = defaultdict(dict)
    direct: dict[tuple[str, str], list[DecodedSolTransfer]] = defaultdict(list)
    for transfer in sorted(set(transfers), key=lambda value: _order(value.location)):
        sender, recipient = transfer.sender, transfer.recipient
        if (
            transfer.lamports < _MIN_TRANSFER_LAMPORTS or sender == recipient
            or sender in excluded or recipient in excluded or recipient not in addresses
        ):
            continue
        if sender in addresses:
            pair = (sender, recipient) if sender < recipient else (recipient, sender)
            direct[pair].append(transfer)
        if transfer.recipient_pre_balance == 0:
            funding[recipient].setdefault(sender, transfer)

    entries: dict[str, dict[str, ChainLocation]] = defaultdict(dict)
    for swap in sorted(swaps, key=lambda trade: _order(trade.location)):
        if swap.wallet in addresses and swap.side == "buy":
            entries[swap.wallet].setdefault(swap.mint, swap.location)

    links = []
    ordered = sorted(addresses)
    for left, right in combinations(ordered, 2):
        transfers_between = tuple(direct.get((left, right), ()))
        shared = tuple(
            SharedFunding(funder, funding[left][funder], funding[right][funder], funder in reviewed_funders)
            for funder in sorted(funding[left].keys() & funding[right].keys())
        )
        overlap = tuple(
            TokenOverlap(mint, entries[left][mint], entries[right][mint], _near(entries[left][mint], entries[right][mint]))
            for mint in sorted(entries[left].keys() & entries[right].keys())
        )
        if not (transfers_between or shared or overlap):
            continue
        repeated = (
            len({item.left.slot for item in overlap if item.near_entry}) >= 2
            and len({item.right.slot for item in overlap if item.near_entry}) >= 2
        )
        corroborated = bool(transfers_between) or any(evidence.operator_reviewed for evidence in shared)
        linked = repeated and corroborated and left not in excluded and right not in excluded
        confidence = Decimal("0.75") if linked else Decimal("0.25") if corroborated or repeated else Decimal("0.10")
        links.append(WalletLink(left, right, transfers_between, shared, overlap, linked, confidence))
    return ClusterResult(_groups(ordered, links), tuple(links), tuple(sorted(service_addresses)), tuple(sorted(high_fanout)))
