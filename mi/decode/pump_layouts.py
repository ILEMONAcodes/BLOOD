"""Relevant instruction accounts and event discriminators from the pinned public IDLs."""

IDL_REVISION = "e244b35ba70864c029411e81ed1bbd4dee4d2926"
PUMP = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
PUMP_SWAP = "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"
WRAPPED_SOL = "So11111111111111111111111111111111111111112"

CURVE_TRADES: dict[bytes, tuple[str, dict[str, int]]] = {
    bytes.fromhex("66063d1201daebea"): (
        "buy",
        {
            "base_mint": 2,
            "bonding_curve": 3,
            "base_vault": 4,
            "user_base": 5,
            "user": 6,
            "base_token_program": 8,
            "event_authority": 10,
        },
    ),
    bytes.fromhex("c2ab1c46684d5b2f"): (
        "buy_exact_quote_in_v2",
        {
            "base_mint": 1,
            "quote_mint": 2,
            "base_token_program": 3,
            "quote_token_program": 4,
            "bonding_curve": 10,
            "base_vault": 11,
            "user": 13,
            "user_base": 14,
            "event_authority": 25,
        },
    ),
    bytes.fromhex("e1f7501ed5b38488"): (
        "buy_exact_quote_in_v3",
        {
            "base_mint": 1,
            "quote_mint": 2,
            "base_token_program": 3,
            "quote_token_program": 4,
            "bonding_curve": 5,
            "base_vault": 6,
            "user": 8,
            "user_base": 9,
            "event_authority": 15,
        },
    ),
    bytes.fromhex("38fc74089edfcd5f"): (
        "buy_exact_sol_in",
        {
            "base_mint": 2,
            "bonding_curve": 3,
            "base_vault": 4,
            "user_base": 5,
            "user": 6,
            "base_token_program": 8,
            "event_authority": 10,
        },
    ),
    bytes.fromhex("b817ee6167c5d33d"): (
        "buy_v2",
        {
            "base_mint": 1,
            "quote_mint": 2,
            "base_token_program": 3,
            "quote_token_program": 4,
            "bonding_curve": 10,
            "base_vault": 11,
            "user": 13,
            "user_base": 14,
            "event_authority": 25,
        },
    ),
    bytes.fromhex("07051dc4f5176550"): (
        "buy_v3",
        {
            "base_mint": 1,
            "quote_mint": 2,
            "base_token_program": 3,
            "quote_token_program": 4,
            "bonding_curve": 5,
            "base_vault": 6,
            "user": 8,
            "user_base": 9,
            "event_authority": 15,
        },
    ),
    bytes.fromhex("33e685a4017f83ad"): (
        "sell",
        {
            "base_mint": 2,
            "bonding_curve": 3,
            "base_vault": 4,
            "user_base": 5,
            "user": 6,
            "base_token_program": 9,
            "event_authority": 10,
        },
    ),
    bytes.fromhex("5df6823ce7e940b2"): (
        "sell_v2",
        {
            "base_mint": 1,
            "quote_mint": 2,
            "base_token_program": 3,
            "quote_token_program": 4,
            "bonding_curve": 10,
            "base_vault": 11,
            "user": 13,
            "user_base": 14,
            "event_authority": 24,
        },
    ),
    bytes.fromhex("1c92de7726c469d5"): (
        "sell_v3",
        {
            "base_mint": 1,
            "quote_mint": 2,
            "base_token_program": 3,
            "quote_token_program": 4,
            "bonding_curve": 5,
            "base_vault": 6,
            "user": 8,
            "user_base": 9,
            "event_authority": 15,
        },
    ),
}

AMM_TRADES: dict[bytes, tuple[str, dict[str, int]]] = {
    bytes.fromhex("66063d1201daebea"): (
        "buy",
        {
            "pool": 0,
            "user": 1,
            "base_mint": 3,
            "quote_mint": 4,
            "user_base": 5,
            "user_quote": 6,
            "base_vault": 7,
            "quote_vault": 8,
            "base_token_program": 11,
            "quote_token_program": 12,
            "event_authority": 15,
        },
    ),
    bytes.fromhex("c62e1552b4d9e870"): (
        "buy_exact_quote_in",
        {
            "pool": 0,
            "user": 1,
            "base_mint": 3,
            "quote_mint": 4,
            "user_base": 5,
            "user_quote": 6,
            "base_vault": 7,
            "quote_vault": 8,
            "base_token_program": 11,
            "quote_token_program": 12,
            "event_authority": 15,
        },
    ),
    bytes.fromhex("c2ab1c46684d5b2f"): (
        "buy_exact_quote_in_v2",
        {
            "pool": 0,
            "user": 1,
            "base_mint": 3,
            "quote_mint": 4,
            "user_base": 5,
            "user_quote": 6,
            "base_vault": 7,
            "quote_vault": 8,
            "base_token_program": 9,
            "quote_token_program": 10,
            "event_authority": 15,
        },
    ),
    bytes.fromhex("b817ee6167c5d33d"): (
        "buy_v2",
        {
            "pool": 0,
            "user": 1,
            "base_mint": 3,
            "quote_mint": 4,
            "user_base": 5,
            "user_quote": 6,
            "base_vault": 7,
            "quote_vault": 8,
            "base_token_program": 9,
            "quote_token_program": 10,
            "event_authority": 15,
        },
    ),
    bytes.fromhex("33e685a4017f83ad"): (
        "sell",
        {
            "pool": 0,
            "user": 1,
            "base_mint": 3,
            "quote_mint": 4,
            "user_base": 5,
            "user_quote": 6,
            "base_vault": 7,
            "quote_vault": 8,
            "base_token_program": 11,
            "quote_token_program": 12,
            "event_authority": 15,
        },
    ),
    bytes.fromhex("5df6823ce7e940b2"): (
        "sell_v2",
        {
            "pool": 0,
            "user": 1,
            "base_mint": 3,
            "quote_mint": 4,
            "user_base": 5,
            "user_quote": 6,
            "base_vault": 7,
            "quote_vault": 8,
            "base_token_program": 9,
            "quote_token_program": 10,
            "event_authority": 15,
        },
    ),
}

MIGRATIONS: dict[bytes, tuple[str, dict[str, int]]] = {
    bytes.fromhex("9beae792ec9ea21e"): (
        "migrate",
        {
            "base_mint": 2,
            "bonding_curve": 3,
            "base_vault": 17,
            "user": 5,
            "base_token_program": 7,
            "pool": 9,
            "pool_authority": 10,
            "quote_mint": 14,
            "quote_vault": 18,
            "event_authority": 22,
        },
    ),
    bytes.fromhex("bbcb121fceedfe29"): (
        "migrate_v2",
        {
            "base_mint": 2,
            "quote_mint": 3,
            "bonding_curve": 4,
            "base_vault": 17,
            "user": 7,
            "pool": 10,
            "pool_authority": 11,
            "quote_vault": 18,
            "base_token_program": 19,
            "quote_token_program": 20,
            "event_authority": 25,
        },
    ),
}

AMM_CREATE: dict[bytes, tuple[str, dict[str, int]]] = {
    bytes.fromhex("e992d18ecf6840bc"): (
        "create_pool",
        {
            "pool": 0,
            "creator": 2,
            "base_mint": 3,
            "quote_mint": 4,
            "user_base": 6,
            "user_quote": 7,
            "base_vault": 9,
            "quote_vault": 10,
            "base_token_program": 13,
            "quote_token_program": 14,
            "event_authority": 16,
        },
    ),
}

TRADE_EVENT = bytes.fromhex("bddb7fd34ee661ee")
POST_COMPLETE_BUY = bytes.fromhex("6fb06d8b316cd5fb")
MIGRATION_EVENT = bytes.fromhex("bde95db95c94ea94")
AMM_BUY_EVENT = bytes.fromhex("67f4521f2cf57777")
AMM_SELL_EVENT = bytes.fromhex("3e2f370aa503dc2a")
CREATE_POOL_EVENT = bytes.fromhex("b1310cd2a076a774")
MULTI_HOP = bytes.fromhex("2b644913e9f66f94")
