def lambda_handler(event, context):
    quantity = event["quantity"]
    if type(quantity) is not int or quantity < 1:
        raise ValueError("invalid quantity")
    return {"total_cents": quantity * event["unit_cents"] - event["discount_cents"],
            "marker": event["marker"], "quantity": quantity}
