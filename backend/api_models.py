"""The base of every request body the API accepts, and the sizes every field may have.

* `In` refuses any field it does not declare (422) and caps every text at TEXT_MAX characters, whatever its name; the types below make
  the cap tighter where the field is known (a name, an e-mail, a note...).
* The limits are never below what the site lets people type today, nor below what the server's own checks already accept (those
  checks still run and still give their own, clearer, error codes): these are the outer wall, not the rule.
* Bodies that are free-form on purpose (the landing content, the panel settings) keep their own limits (landing_limits.py,
  admin_ui_settings.py) and are not touched here.
"""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

TEXT_MAX = 2000


class In(BaseModel):
    """A request body: unknown fields are refused, every text is capped."""
    model_config = ConfigDict(extra="forbid", str_max_length=TEXT_MAX)


Name = Annotated[str, Field(max_length=120)]                 # people (the server's own check allows 100 / 120)
Email = Annotated[str, Field(max_length=254)]
Short = Annotated[str, Field(max_length=200)]                # titles, subjects, labels, reasons
Note = Annotated[str, Field(max_length=1000)]                # notes (the server's own check: 300)
Message = Annotated[str, Field(max_length=3000)]             # the contact form lets people write 3000
Url = Annotated[str, Field(max_length=500)]
Token = Annotated[str, Field(max_length=200)]                # an id of the login, a version, a key
Challenge = Annotated[str, Field(max_length=4000)]           # the solved anti-robot challenge (base64 of a JSON: a few hundred characters)
Code = Annotated[str, Field(max_length=40)]                  # a fixed word: an action, a status, a type, a country, a language
Day = Annotated[str, Field(max_length=10)]                   # YYYY-MM-DD (the server checks the format and answers with its own code)
Hour = Annotated[str, Field(max_length=5)]                   # HH:MM
Moment = Annotated[str, Field(max_length=40)]                # a date and time (ISO)
Id = Annotated[int, Field(ge=1, le=2_147_483_647)]
Count = Annotated[int, Field(ge=0, le=1000)]
Money = Annotated[float, Field(ge=0, le=100_000)]
Ids = Annotated[list[Id], Field(max_length=1000)]
Recipients = Annotated[list[Email], Field(max_length=20)]
