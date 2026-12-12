import pytest

from mi.decode.pump import ChainLocation, DecodedSolTransfer, DecodedSwap
from mi.decode.pump_layouts import PUMP
from mi.wallets.clustering import cluster_wallets, independent_confirmations


def _trade(wallet: str, mint: str, slot: int, *, inner_index: int | None = None) -> DecodedSwap:
    return DecodedSwap(
        ChainLocation(f"{wallet}-{slot}", slot, 0, inner_index, slot // 3),
        PUMP, f"pool-{mint}", wallet, mint, "test-token-program", "buy", 100, 10, 100, 10,
    )


def _fund(sender: str, recipient: str, *, lamports: int = 25_000_000) -> DecodedSolTransfer:
    return DecodedSolTransfer(ChainLocation(f"{sender}-{recipient}", 1, 0, None, 1), sender, recipient, lamports, 0)


def test_confirmations_count_a_cluster_once_and_ignore_overlap_only() -> None:
    first, second = 100, 200
    trades = [
        _trade("A", "mint-1", first), _trade("B", "mint-1", first),
        _trade("A", "mint-2", second), _trade("B", "mint-2", second + 3),
        _trade("C", "mint-1", 400), _trade("C", "mint-2", 500),
    ]
    transfer = _fund("A", "B")
    result = cluster_wallets(
        {"A", "B", "C"}, trades, [transfer, transfer, _fund("C", "A", lamports=1)],
        service_addresses=set(), reviewed_funders=set(),
    )
    assert result.groups == (("A", "B"), ("C",))
    assert independent_confirmations({"A", "B", "C"}, result) == 2
    assert independent_confirmations({"B", "C"}, result) == 2
    assert independent_confirmations({"A", "B"}, result) == 1
    with pytest.raises(ValueError, match="every selected wallet"):
        independent_confirmations({"unknown"}, result)
    linked = [edge for edge in result.links if edge.linked]
    assert len(linked) == 1 and linked[0].direct_transfers == (transfer,)
    assert all(item.near_entry for item in linked[0].token_overlap)
    assert len(result.links) == 3


def test_shared_funders_require_review_and_known_or_high_fanout_services_are_excluded() -> None:
    trades = [_trade(wallet, f"mint-{slot}", slot) for wallet in ("A", "B") for slot in (100, 200)]
    private = [_fund("private", recipient) for recipient in ("A", "B")]
    service = [_fund("service", recipient) for recipient in ("A", "B")]
    fanout = [_fund("fanout", recipient) for recipient in ("A", "B", "outside-1", "outside-2", "outside-3")]
    addresses = {"A", "B", "service", "fanout"}
    raw = private + service + fanout
    unresolved = cluster_wallets(
        addresses, trades, raw, service_addresses={"service"}, reviewed_funders={"fanout"},
    )
    assert unresolved.groups == (("A",), ("B",), ("fanout",), ("service",))
    assert unresolved.high_fanout_senders == ("fanout",)
    assert independent_confirmations(addresses, unresolved) == 2
    assert [item.funder for item in unresolved.links[0].shared_funding] == ["private"]
    assert not unresolved.links[0].shared_funding[0].operator_reviewed

    reviewed = cluster_wallets(
        addresses, trades, raw, service_addresses={"service"}, reviewed_funders={"private"},
    )
    assert reviewed.groups[0] == ("A", "B")
    assert reviewed.links[0].shared_funding[0].operator_reviewed
    assert independent_confirmations(addresses, reviewed) == 1


def test_two_mints_in_same_transaction_do_not_count_as_repeated_entries() -> None:
    trades = [
        _trade(wallet, f"mint-{index}", 100, inner_index=index)
        for wallet in ("A", "B") for index in range(2)
    ]
    result = cluster_wallets(
        {"A", "B"}, trades, [_fund("A", "B")], service_addresses=set(), reviewed_funders=set(),
    )
    assert result.groups == (("A",), ("B",))
    assert len(result.links[0].token_overlap) == 2 and not result.links[0].linked
