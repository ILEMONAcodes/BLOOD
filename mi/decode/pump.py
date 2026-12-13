import struct
from dataclasses import dataclass, field, replace
from typing import Literal, cast

from mi.decode.pump_layouts import (
    AMM_BUY_EVENT,
    AMM_CREATE,
    AMM_SELL_EVENT,
    AMM_TRADES,
    COMPUTE_BUDGET,
    CREATE_POOL_EVENT,
    CURVE_TRADES,
    MIGRATION_EVENT,
    MIGRATIONS,
    MULTI_HOP,
    POST_COMPLETE_BUY,
    PUMP,
    PUMP_SWAP,
    TRADE_EVENT,
    WRAPPED_SOL,
)

_TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
_TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
_SYSTEM = "11111111111111111111111111111111"
_TOKEN_PROGRAMS = frozenset({_TOKEN, _TOKEN_2022})
_EVENT_CPI = bytes.fromhex("e445a52e51cb9a1d")
_PROGRAMS = frozenset({PUMP, PUMP_SWAP})
# Jupiter's public instruction-parser IDL, Jupiter v6 `route`.
_JUPITER = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
_JUPITER_ROUTE = bytes.fromhex("e517cb977ae3ad2a")
_BASE58 = {
    char: i
    for i, char in enumerate(
        "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    )
}


class DecodeError(ValueError):
    """The supplied chain evidence is missing or inconsistent."""


@dataclass(frozen=True, slots=True)
class ChainLocation:
    signature: str
    slot: int
    instruction_index: int
    inner_index: int | None
    block_time: int | None


@dataclass(frozen=True, slots=True)
class DecodedSwap:
    location: ChainLocation
    program: str
    pool: str
    wallet: str
    mint: str
    token_program: str
    side: Literal["buy", "sell"]
    base_amount: int
    quote_amount: int
    wallet_base_transfer: int
    wallet_quote_transfer: int | None
    routing_fee_lamports: int | None = 0


@dataclass(frozen=True, slots=True)
class DecodedMigration:
    location: ChainLocation
    pool: str
    bonding_curve: str
    mint: str
    token_program: str
    base_amount: int
    quote_amount: int


@dataclass(frozen=True, slots=True)
class DecodedSolTransfer:
    location: ChainLocation
    sender: str
    recipient: str
    lamports: int
    recipient_pre_balance: int | None


@dataclass(frozen=True, slots=True)
class DecodedTokenBurn:
    account: str
    mint: str
    amount: int


@dataclass(frozen=True, slots=True)
class DecodeIssue:
    location: ChainLocation
    reason: str


@dataclass(frozen=True, slots=True)
class DecodedTransaction:
    swaps: tuple[DecodedSwap, ...] = ()
    migrations: tuple[DecodedMigration, ...] = ()
    issues: tuple[DecodeIssue, ...] = ()
    standalone_sol_transfers: tuple[DecodedSolTransfer, ...] = ()
    burns: tuple[DecodedTokenBurn, ...] = ()


@dataclass(slots=True)
class _Instruction:
    location: ChainLocation
    program: str
    accounts: tuple[str, ...]
    data: bytes
    children: list["_Instruction"] = field(default_factory=list)


def decode_transaction(transaction: dict[str, object]) -> DecodedTransaction:
    """Decode the raw JSON form of a finalized, successful Solana transaction."""
    meta = _object(transaction.get("meta"))
    if "err" not in meta:
        raise DecodeError("Missing transaction status")
    if meta["err"] is not None:
        return DecodedTransaction()

    slot = _index(transaction.get("slot"))
    timestamp = transaction.get("blockTime")
    if timestamp is not None and type(timestamp) is not int:
        raise DecodeError("Invalid block time")
    wire_transaction = _object(transaction.get("transaction"))
    signatures = _strings(wire_transaction.get("signatures"))
    if not signatures:
        raise DecodeError("Missing transaction signature")
    message = _object(wire_transaction.get("message"))
    accounts = _strings(message.get("accountKeys"))
    if (loaded := meta.get("loadedAddresses")) is not None:
        addresses = _object(loaded)
        accounts.extend(_strings(addresses.get("writable")))
        accounts.extend(_strings(addresses.get("readonly")))

    groups: dict[int, list[object]] = {}
    if (inner := meta.get("innerInstructions")) is not None:
        for item in _items(inner):
            group = _object(item)
            index = _index(group.get("index"))
            if index in groups:
                raise DecodeError("Duplicate inner-instruction group")
            groups[index] = _items(group.get("instructions"))

    swaps: list[DecodedSwap] = []
    migrations: list[DecodedMigration] = []
    issues: list[DecodeIssue] = []
    transfers: list[DecodedSolTransfer] = []
    burns: list[DecodedTokenBurn] = []
    transfers_only = True
    outer = _items(message.get("instructions"))
    if any(index >= len(outer) for index in groups):
        raise DecodeError("Inner instructions refer to an unknown outer instruction")
    for index, value in enumerate(outer):
        location = ChainLocation(signatures[0], slot, index, None, timestamp)
        root = _instruction(value, accounts, location)
        instructions = [root]
        if root.program != COMPUTE_BUDGET:
            lamports = _system_lamports(root)
            if lamports is None or len(root.accounts) != 2 or groups.get(index):
                transfers_only = False
            elif lamports:
                sender, recipient = root.accounts
                pre_balances = meta.get("preBalances")
                pre = (
                    pre_balances[accounts.index(recipient)]
                    if isinstance(pre_balances, list) and len(pre_balances) == len(accounts) else None
                )
                transfers.append(DecodedSolTransfer(location, sender, recipient, lamports, _optional_balance(pre)))
        stack = [root]
        for inner_index, inner_value in enumerate(groups.get(index, ())):
            depth = _object(inner_value).get("stackHeight")
            if type(depth) is not int or not 2 <= depth <= len(stack) + 1:
                # Without call depth a CPI cannot be assigned safely to a trade in the group.
                issues.append(
                    DecodeIssue(location, "Missing or invalid CPI call depth")
                )
                break
            del stack[depth - 1 :]
            child = _instruction(
                inner_value,
                accounts,
                ChainLocation(signatures[0], slot, index, inner_index, timestamp),
            )
            stack[-1].children.append(child)
            stack.append(child)
            instructions.append(child)
        else:
            burns.extend(burn for instruction in instructions if (burn := _token_burn(instruction)) is not None)
            _decode(root, swaps, migrations, issues)
    return DecodedTransaction(
        tuple(swaps), tuple(migrations), tuple(issues), tuple(transfers) if transfers_only else (), tuple(burns),
    )


def _token_burn(instruction: _Instruction) -> DecodedTokenBurn | None:
    if instruction.program not in _TOKEN_PROGRAMS or len(instruction.accounts) < 3:
        return None
    data = instruction.data
    if (data[:1], len(data)) not in {(b"\x08", 9), (b"\x0f", 10)}:
        return None
    amount = _u64(data, 1)
    return DecodedTokenBurn(instruction.accounts[0], instruction.accounts[1], amount) if amount else None


def _instruction(
    value: object, accounts: list[str], location: ChainLocation
) -> _Instruction:
    row = _object(value)
    try:
        program = accounts[_index(row.get("programIdIndex"))]
        if program not in _PROGRAMS | _TOKEN_PROGRAMS | {_JUPITER, _SYSTEM}:
            return _Instruction(location, program, (), b"")
        selected = tuple(
            accounts[_index(index)] for index in _items(row.get("accounts"))
        )
    except IndexError:
        raise DecodeError("Instruction uses an unknown account") from None
    encoded = row.get("data")
    if not isinstance(encoded, str):
        raise DecodeError("Missing instruction data")
    return _Instruction(location, program, selected, _base58(encoded))


def _decode(
    instruction: _Instruction,
    swaps: list[DecodedSwap],
    migrations: list[DecodedMigration],
    issues: list[DecodeIssue],
) -> None:
    tag = instruction.data[:8]
    try:
        if instruction.program == PUMP_SWAP and tag == MULTI_HOP:
            raise DecodeError("PumpSwap multi-hop trade is unsupported")
        if instruction.program == PUMP and tag in MIGRATIONS:
            migrations.append(_migration(instruction, MIGRATIONS[tag][1]))
            return
        layouts = CURVE_TRADES if instruction.program == PUMP else AMM_TRADES
        if instruction.program in _PROGRAMS and tag in layouts:
            name, fields = layouts[tag]
            swaps.append(_swap(instruction, name, fields))
            return
        if instruction.program in _PROGRAMS and any(
            child.program == instruction.program
            and child.data[:8] == _EVENT_CPI
            and child.data[8:16]
            in (TRADE_EVENT, AMM_BUY_EVENT, AMM_SELL_EVENT, MIGRATION_EVENT)
            for child in instruction.children
        ):
            raise DecodeError("Pump event belongs to an unsupported instruction")
    except (DecodeError, struct.error, IndexError) as error:
        reason = (
            str(error)
            if isinstance(error, DecodeError)
            else "Truncated Pump event or instruction accounts"
        )
        issues.append(DecodeIssue(instruction.location, reason))
        return

    previous_swaps = len(swaps)
    for child in instruction.children:
        _decode(child, swaps, migrations, issues)
    if instruction.program == _JUPITER:
        routed = swaps[previous_swaps:]
        if len(routed) == 1:
            swaps[previous_swaps] = replace(routed[0], routing_fee_lamports=_jupiter_fee(instruction, routed[0]))
        elif routed:
            swaps[previous_swaps:] = [replace(swap, routing_fee_lamports=None) for swap in routed]


def _jupiter_fee(route: _Instruction, swap: DecodedSwap) -> int | None:
    # Verify a top-level route with one direct PumpSwap leg and the same user accounts.
    if (
        route.location.inner_index is not None or route.data[:8] != _JUPITER_ROUTE
        or len(route.data) < 35 or int.from_bytes(route.data[8:12], "little") != 1
        or len(route.accounts) < 9 or route.accounts[1] != swap.wallet
        or swap.program != PUMP_SWAP or swap.wallet_quote_transfer is None
    ):
        return None
    leg = next((child for child in route.children if child.location == swap.location), None)
    if leg is None:
        return None
    _, fields = AMM_TRADES[leg.data[:8]]
    base, quote = (leg.accounts[fields[key]] for key in ("user_base", "user_quote"))
    if leg.accounts[fields["base_mint"]] == WRAPPED_SOL:
        base, quote = quote, base
    buy = swap.side == "buy"
    source, destination = (quote, base) if buy else (base, quote)
    destination_mint = swap.mint if buy else WRAPPED_SOL
    if route.accounts[2:4] != (source, destination) or route.accounts[4] not in (_JUPITER, destination):
        return None
    if route.accounts[5] != destination_mint:
        return None

    fee_account = route.accounts[6]
    route_input = _u64(route.data, len(route.data) - 19)
    fee_bps = route.data[-1]
    expected_fee = (route_input if buy else swap.wallet_quote_transfer) * fee_bps // 10_000
    # A buy can leave some of the declared input unspent in its source account.
    if buy and swap.wallet_quote_transfer + expected_fee > route_input:
        return None
    if not buy and swap.wallet_base_transfer != route_input:
        return None
    fee = 0
    for child in route.children:
        if child is leg or (
            child.program == _JUPITER and child.accounts == (route.accounts[7],)
            and child.data.startswith(_EVENT_CPI) and not child.children
        ):
            continue
        amount = _jupiter_fee_transfer(child, swap.wallet, quote, fee_account)
        if amount is None:
            return None
        fee += amount
    return fee if fee == expected_fee else None


def _jupiter_fee_transfer(instruction: _Instruction, wallet: str, quote: str, destination: str) -> int | None:
    if instruction.program != _TOKEN or instruction.children or destination in (quote, _JUPITER):
        return None
    expected_accounts: tuple[str, ...]
    if len(instruction.data) == 9 and instruction.data[:1] == b"\x03":
        expected_accounts = (quote, destination, wallet)
    elif len(instruction.data) == 10 and instruction.data[:1] == b"\x0c":
        expected_accounts = (quote, WRAPPED_SOL, destination, wallet)
    else:
        return None
    return _u64(instruction.data, 1) if instruction.accounts == expected_accounts else None


def _swap(instruction: _Instruction, name: str, fields: dict[str, int]) -> DecodedSwap:
    buy = name.startswith("buy")
    base_mint = instruction.accounts[fields["base_mint"]]
    quote_mint = (
        instruction.accounts[fields["quote_mint"]]
        if "quote_mint" in fields
        else WRAPPED_SOL
    )
    if (base_mint == WRAPPED_SOL) == (quote_mint == WRAPPED_SOL):
        raise DecodeError("Swap does not have exactly one SOL side")
    wallet = instruction.accounts[fields["user"]]
    base_program = instruction.accounts[fields["base_token_program"]]
    user_base = instruction.accounts[fields["user_base"]]
    base_vault = instruction.accounts[fields["base_vault"]]
    curve = instruction.program == PUMP
    if curve:
        if quote_mint != WRAPPED_SOL:
            raise DecodeError("Unsupported bonding-curve quote asset")
        if _events(instruction, fields, POST_COMPLETE_BUY):
            raise DecodeError("Synthetic migration buy has an unsupported second leg")
        event = _event(instruction, fields, TRADE_EVENT)
        if (
            not _pubkey_matches(event, 0, base_mint)
            or not _pubkey_matches(event, 49, wallet)
            or event[48] != int(buy)
        ):
            raise DecodeError("Curve event does not match the instruction")
        pool = instruction.accounts[fields["bonding_curve"]]
        quote_amount, base_amount = _u64(event, 32), _u64(event, 40)
        wallet_quote_transfer = _native_debit(instruction, wallet) if buy else None
        if wallet_quote_transfer is not None and wallet_quote_transfer < quote_amount:
            raise DecodeError("Curve SOL transfers are below the executed quote amount")
    else:
        event = _event(instruction, fields, AMM_BUY_EVENT if buy else AMM_SELL_EVENT)
        pool = instruction.accounts[fields["pool"]]
        if not _pubkey_matches(event, 112, pool) or not _pubkey_matches(
            event, 144, wallet
        ):
            raise DecodeError("PumpSwap event does not match the instruction")
        base_amount, quote_amount = _u64(event, 8), _u64(event, 56)
        quote_program = instruction.accounts[fields["quote_token_program"]]
        user_quote = instruction.accounts[fields["user_quote"]]
        quote_vault = instruction.accounts[fields["quote_vault"]]
        # For buys the user pays fees in additional transfers from the same quote account.
        wallet_quote_transfer = _transferred(
            instruction,
            quote_program,
            quote_mint,
            user_quote if buy else quote_vault,
            None if buy else user_quote,
        )
        # For exact-quote buys the executed spend is emitted as quote_amount_in.
        reported_wallet_quote = (
            quote_amount if name.startswith("buy_exact_quote_in") else _u64(event, 104)
        )
        if wallet_quote_transfer != reported_wallet_quote:
            raise DecodeError(
                "PumpSwap quote transfers disagree with the executed event"
            )

    if base_amount <= 0 or quote_amount <= 0:
        raise DecodeError("Trade event has a zero principal amount")
    source, destination = (base_vault, user_base) if buy else (user_base, base_vault)
    if (
        _transferred(instruction, base_program, base_mint, source, destination)
        != base_amount
    ):
        raise DecodeError("Base-token transfers disagree with the executed event")
    wallet_base_transfer = base_amount
    if base_mint == WRAPPED_SOL:
        base_mint = quote_mint
        base_program = instruction.accounts[fields["quote_token_program"]]
        base_amount, quote_amount = quote_amount, base_amount
        if wallet_quote_transfer is None:
            raise DecodeError("Inverted pool is missing its quote transfer")
        wallet_base_transfer, wallet_quote_transfer = (
            wallet_quote_transfer,
            wallet_base_transfer,
        )
        buy = not buy
    return DecodedSwap(
        instruction.location,
        instruction.program,
        pool,
        wallet,
        base_mint,
        base_program,
        "buy" if buy else "sell",
        base_amount,
        quote_amount,
        wallet_base_transfer,
        wallet_quote_transfer,
    )


def _migration(instruction: _Instruction, fields: dict[str, int]) -> DecodedMigration:
    mint = instruction.accounts[fields["base_mint"]]
    quote = instruction.accounts[fields["quote_mint"]]
    if quote != WRAPPED_SOL or mint == WRAPPED_SOL:
        raise DecodeError("Migration does not have a SOL quote")
    pool = instruction.accounts[fields["pool"]]
    curve = instruction.accounts[fields["bonding_curve"]]
    event = _event(instruction, fields, MIGRATION_EVENT)
    if not all(
        _pubkey_matches(event, offset, account)
        for offset, account in (
            (0, instruction.accounts[fields["user"]]),
            (32, mint),
            (88, curve),
            (128, pool),
        )
    ):
        raise DecodeError("Migration event does not match the instruction")
    if len(event) != 160 and (
        len(event) < 192 or event[160:192] not in (_base58(quote), bytes(32))
    ):
        raise DecodeError("Migration event has an invalid quote mint")

    candidates = [
        child
        for child in instruction.children
        if child.program == PUMP_SWAP and child.data[:8] in AMM_CREATE
    ]
    if len(candidates) != 1:
        raise DecodeError("Migration is missing a unique PumpSwap pool creation")
    create = candidates[0]
    _, accounts = AMM_CREATE[create.data[:8]]
    token_program = create.accounts[accounts["base_token_program"]]
    permitted_programs = {instruction.accounts[fields["base_token_program"]]}
    if "legacy_token_2022_program" in fields:
        permitted_programs.add(
            instruction.accounts[fields["legacy_token_2022_program"]]
        )
    if token_program not in _TOKEN_PROGRAMS or token_program not in permitted_programs:
        raise DecodeError("Migration did not declare the pool's base token program")
    for name, expected in (
        ("pool", pool),
        ("base_mint", mint),
        ("quote_mint", quote),
        ("creator", instruction.accounts[fields["pool_authority"]]),
    ):
        if create.accounts[accounts[name]] != expected:
            raise DecodeError("Migration and pool creation accounts disagree")
    pool_event = _event(create, accounts, CREATE_POOL_EVENT)
    if struct.unpack_from("<H", pool_event, 8)[0] != 0 or not all(
        _pubkey_matches(pool_event, offset, account)
        for offset, account in ((42, mint), (74, quote), (165, pool))
    ):
        raise DecodeError("Migration did not create the matching canonical pool")
    base_amount, quote_amount = struct.unpack_from("<QQ", event, 64)
    if min(base_amount, quote_amount) <= 0 or (
        base_amount,
        quote_amount,
    ) != struct.unpack_from("<QQ", pool_event, 108):
        raise DecodeError("Migration liquidity disagrees with pool creation")
    return DecodedMigration(
        instruction.location,
        pool,
        curve,
        mint,
        token_program,
        base_amount,
        quote_amount,
    )


def _transferred(
    parent: _Instruction, program: str, mint: str, source: str, destination: str | None
) -> int:
    if program not in _TOKEN_PROGRAMS:
        raise DecodeError("Unsupported token program")
    amount = 0
    for child in parent.children:
        if (
            child.program != program
            or not child.accounts
            or child.accounts[0] != source
        ):
            continue
        if child.data[:1] == b"\x03" and len(child.data) == 9:
            target = child.accounts[1]
        elif (
            child.data[:1] == b"\x0c"
            and len(child.data) == 10
            and child.accounts[1] == mint
        ):
            target = child.accounts[2]
        else:
            continue
        if destination is None or target == destination:
            amount += _u64(child.data, 1)
    return amount


def _native_debit(instruction: _Instruction, wallet: str) -> int:
    return sum(
        lamports
        for child in instruction.children
        if child.accounts[:1] == (wallet,) and (lamports := _system_lamports(child)) is not None
    )


def _system_lamports(instruction: _Instruction) -> int | None:
    if instruction.program == _SYSTEM and len(instruction.data) == 12 and instruction.data[:4] == b"\x02\x00\x00\x00":
        return _u64(instruction.data, 4)
    return None


def _optional_balance(value: object) -> int | None:
    return value if type(value) is int and 0 <= value < 2**64 else None


def _events(
    instruction: _Instruction, fields: dict[str, int], discriminator: bytes
) -> list[bytes]:
    authority = instruction.accounts[fields["event_authority"]]
    tag = _EVENT_CPI + discriminator
    return [
        child.data[16:]
        for child in instruction.children
        if child.program == instruction.program
        and child.accounts == (authority,)
        and child.data.startswith(tag)
    ]


def _event(
    instruction: _Instruction, fields: dict[str, int], discriminator: bytes
) -> bytes:
    events = _events(instruction, fields, discriminator)
    if len(events) != 1:
        raise DecodeError("Expected one matching Pump event CPI")
    return events[0]


def _u64(payload: bytes, offset: int) -> int:
    return int(struct.unpack_from("<Q", payload, offset)[0])


def _pubkey_matches(payload: bytes, offset: int, key: str) -> bool:
    return offset + 32 <= len(payload) and payload[offset : offset + 32] == _base58(key)


def _base58(value: str) -> bytes:
    number = 0
    try:
        for character in value:
            number = number * 58 + _BASE58[character]
    except KeyError:
        raise DecodeError("Invalid Base58 in transaction") from None
    leading_zeroes = len(value) - len(value.lstrip("1"))
    return bytes(leading_zeroes) + number.to_bytes(
        (number.bit_length() + 7) // 8, "big"
    )


def _index(value: object) -> int:
    if type(value) is not int or value < 0:
        raise DecodeError("Expected a nonnegative integer")
    return value


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise DecodeError("Expected a transaction object")
    return cast(dict[str, object], value)


def _items(value: object) -> list[object]:
    if not isinstance(value, list):
        raise DecodeError("Expected a transaction array")
    return value


def _strings(value: object) -> list[str]:
    items = _items(value)
    if any(not isinstance(item, str) or not item for item in items):
        raise DecodeError("Expected an array of nonempty addresses or signatures")
    return cast(list[str], items.copy())
