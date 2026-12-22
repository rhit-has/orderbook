"""Verify the previous paper batch before allowing another trading decision."""
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode


def reconcile(api, batch, held):
    """Require each expected fill and the exact resulting account inventory."""
    if batch.get("status") != "submitted" or "positions_before" not in batch:
        raise SystemExit("Incomplete, failed or legacy submission. Reconcile the journal manually before proceeding.")
    expected = batch["positions_before"].copy()
    if any(type(q) is not int for q in expected.values()):
        raise SystemExit("Invalid journal positions. Reconcile manually.")
    fills = []
    seen = set()
    for entry in batch["orders"]:
        symbol, signed = entry["symbol"], entry["order"]
        client_id = f"qt-{batch['session']}-{symbol}"
        if (symbol in seen or type(signed) is not int or not signed
                or entry.get("client_order_id") != client_id):
            raise SystemExit("Invalid journal order. Reconcile manually.")
        seen.add(symbol)
        try:
            order = api.call("GET", "/v2/orders:by_client_order_id?" + urlencode({"client_order_id": client_id}))
            if (order["client_order_id"] != client_id or order["symbol"] != symbol
                    or order["side"] != ("buy" if signed > 0 else "sell")
                    or Decimal(order["qty"]) != abs(signed)):
                raise SystemExit(f"{client_id} does not match the journal. Reconcile manually.")
            if order["status"] != "filled" or Decimal(order["filled_qty"]) != abs(signed):
                raise SystemExit(f"{client_id} is not fully filled ({order['status']}). Check the broker before retrying.")
            price = Decimal(order["filled_avg_price"])
            if not price.is_finite() or price <= 0:
                raise ValueError("invalid fill price")
        except (KeyError, TypeError, ValueError, RuntimeError, InvalidOperation) as exc:
            raise SystemExit(f"Cannot verify fill for {client_id}. Reconcile with the broker.") from exc
        expected[symbol] = expected.get(symbol, 0) + signed
        fills.append({**entry, "status": "filled", "filled_qty": abs(signed), "filled_avg_price": str(price)})

    expected = {s: q for s, q in expected.items() if q}
    if expected != {s: q for s, q in held.items() if q}:
        raise SystemExit("Broker positions disagree with confirmed fills. Reconcile manually.")
    return {**batch, "orders": fills, "positions_after": expected, "status": "reconciled"}
