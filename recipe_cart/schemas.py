"""Data shapes for a dish request, Instamart products and the proposed cart."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from recipe_cart.packs import Pack

Unit = Literal["g", "ml", "pcs"]


class Ingredient(BaseModel):
    name: str
    search: str = ""          # Instamart query; defaults to name
    qty: float = Field(gt=0)  # a suggestion, used only to pick pack counts
    unit: Unit
    optional: bool = False

    @field_validator("name", "search")
    @classmethod
    def _clean(cls, v: str) -> str:
        return " ".join(v.lower().split())

    @model_validator(mode="after")
    def _default_search(self):
        if not self.name:
            raise ValueError("ingredient needs a name")
        if not self.search:
            self.search = self.name
        return self


class DishRequest(BaseModel):
    dish: str
    servings: int = Field(ge=1, le=12)
    items: list[Ingredient]
    source: Literal["groq", "recipe_book", "typed"] = "typed"


@dataclass(frozen=True)
class ProductOption:
    spin_id: str
    name: str
    brand: str
    pack_text: str
    pack: Pack | None
    price: float
    mrp: float | None
    rating: float | None
    max_quantity: int | None
    in_stock: bool
    similar: bool = False   # came from Swiggy's "similarProducts", not a direct hit
    go_to: bool = False     # one of the user's usual items
    image_url: str | None = None   # Instamart's product photo, only from Swiggy's own image host
    sku_id: str | None = None      # passed to update_cart with spin_id when adding to the cart


@dataclass
class CartLine:
    ingredient: Ingredient
    product: ProductOption
    packs: int
    line_total: float
    flags: list[str] = field(default_factory=list)


@dataclass
class CartProposal:
    dish: str
    servings: int
    lines: list[CartLine]
    missing: list[Ingredient]
    skipped_pantry: list[Ingredient]
    dropped_optional: list[Ingredient]
    total: float
    budget: float | None
    flags: list[str] = field(default_factory=list)
