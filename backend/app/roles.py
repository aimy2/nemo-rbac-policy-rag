"""Role -> document access-level mapping (unchanged semantics from the prototype)."""

ROLE_HIERARCHY = {
    "public": ["public"],
    "engineering": ["public", "engineering"],
    "admin": ["public", "engineering", "admin"],
}

ACCESS_LEVELS = list(ROLE_HIERARCHY.keys())


def allowed_levels(role: str) -> list[str]:
    try:
        return ROLE_HIERARCHY[role]
    except KeyError:
        raise ValueError(f"Unknown role: {role}") from None
