"""What newswitch takes in from outside (files, boards, cameras) as pydantic models: checked where
it comes in, typed from there on.

A `Record` is ours: a file newswitch or optismall writes. It is frozen, refuses a key it does not
know, and says everything that is wrong at once (`read`). A `Reply` is somebody else's: a board's
firmware, a camera's library. It takes the keys it knows and passes over the rest, because the next
firmware may say more.

A mapping stays where its keys are the microscope's own names (its detectors, its variables): those
are looked up, and the description says which there are. It never stands for a thing with known
fields.
"""

from __future__ import annotations

from typing import Annotated, Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from newswitch.instrument.errors import SpecError, problems_of

#: A number that is one: no nan, no infinity, and no text that looks like one.
Real = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Positive = Annotated[float, Field(strict=True, allow_inf_nan=False, gt=0.0)]
#: How much of something: none, or some.
Amount = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=0.0)]


class Record(BaseModel):
    """Something with known fields, in a file of ours."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Reply(BaseModel):
    """What something that is not ours says: what is known of it."""

    model_config = ConfigDict(frozen=True, extra="ignore", populate_by_name=True)


R = TypeVar("R", bound=BaseModel)


def read(model: type[R], data: Any, where: str) -> R:  # noqa: ANN401 - raw input of any shape
    """`data` as a `model`.

    Raises:
        SpecError: It is none. Every problem is listed, after `where` it is from.
    """
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise SpecError(f"{where}: " + "; ".join(problems_of(exc))) from exc
