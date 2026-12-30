class DefterError(Exception):
    """Bu paketin fırlattığı bütün hataların atası."""


class SqlError(DefterError):
    """Sorgu yazımı ya da anlamı hatalı."""

    def __init__(self, message: str, sql: str = "", position: int | None = None):
        super().__init__(message)
        self.message = message
        self.sql = sql
        self.position = position

    def __str__(self) -> str:
        if self.position is None or not self.sql:
            return self.message
        start = self.sql.rfind("\n", 0, self.position) + 1
        end = self.sql.find("\n", self.position)
        line = self.sql[start : end if end >= 0 else len(self.sql)]
        return f"{self.message}\n  {line}\n  {' ' * (self.position - start)}^"


class ConstraintError(DefterError):
    """NOT NULL, UNIQUE ya da sütun türü kuralı bozuldu."""


class CorruptError(DefterError):
    """Dosyanın içeriği beklenen biçimde değil."""


class LockedError(DefterError):
    """Dosya başka bir süreç tarafından açık."""
