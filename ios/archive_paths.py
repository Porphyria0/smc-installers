def expansion_relative(name: str) -> str:
    if type(name) is not str:
        raise ValueError("name must be an exact str")
    base = name[7:] if name.startswith("extend/") else name
    if not base or base in (".", ".."):
        raise ValueError("invalid name")
    if len(base) > 180:
        raise ValueError("basename too long")
    if base[0] == "." or base[-1] == ".":
        raise ValueError("invalid dot placement")
    if any(
        not (
            "a" <= c <= "z"
            or "A" <= c <= "Z"
            or "0" <= c <= "9"
            or c in "_-."
        )
        for c in base
    ):
        raise ValueError("invalid character")
    return base