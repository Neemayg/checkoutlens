"""Indian currency formatting. All amounts are integer paise."""


def _group_indian(n: int) -> str:
    """Group digits the Indian way: 104800 -> '1,04,800'."""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    pairs: list[str] = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    if head:
        pairs.insert(0, head)
    return ",".join(pairs) + "," + tail


def format_inr(paise: int) -> str:
    """₹ amount with Indian grouping; paise shown only when non-zero."""
    if paise < 0:
        return "−" + format_inr(-paise)
    rupees, rem = divmod(paise, 100)
    text = "₹" + _group_indian(rupees)
    return f"{text}.{rem:02d}" if rem else text
