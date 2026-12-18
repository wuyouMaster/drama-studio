"""Typed vector overlays. Points live on the visible video rectangle, independent of the device."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Coordinate = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]
Point = Annotated[list[Coordinate], Field(min_length=2, max_length=2)]


class Stroke(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: Literal["ellipse", "arrow", "pen"]
    color: Literal["mint", "amber", "red"]
    points: list[Point] = Field(min_length=2, max_length=256)

    @model_validator(mode="after")
    def geometry(self):
        if self.tool != "pen" and len(self.points) != 2:
            raise ValueError("圈选和箭头须有两个端点")
        x, y = self.points[0]
        if self.tool == "ellipse" and (x == self.points[1][0] or y == self.points[1][1]):
            raise ValueError("请拖动圈选画面")
        if all(point == self.points[0] for point in self.points[1:]):
            raise ValueError("请拖动画笔")
        return self


class Drawing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strokes: list[Stroke] = Field(min_length=1, max_length=24)
