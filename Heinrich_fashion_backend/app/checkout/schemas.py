from typing import Literal

from pydantic import BaseModel, Field, model_validator


class CartItemInput(BaseModel):
    variant_id: str = Field(min_length=1, max_length=36)
    quantity: int = Field(ge=1, le=100)


class CheckoutContact(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    phone: str = Field(min_length=3, max_length=40)
    email: str | None = Field(default=None, max_length=254)


class DeliveryAddressInput(BaseModel):
    city_code: str = Field(min_length=1, max_length=80)
    zone_code: str = Field(min_length=1, max_length=80)
    street: str = Field(min_length=1, max_length=500)
    landmark: str | None = Field(default=None, max_length=240)
    instructions: str | None = Field(default=None, max_length=500)


class CheckoutInput(BaseModel):
    contact: CheckoutContact
    fulfillment_method: Literal["delivery", "pickup"]
    address: DeliveryAddressInput | None = None
    pickup_location_id: str | None = Field(default=None, max_length=36)
    promo_code: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def validate_fulfillment(self):
        if self.fulfillment_method == "delivery" and self.address is None:
            raise ValueError("Delivery requires an address")
        if self.fulfillment_method == "pickup" and not self.pickup_location_id:
            raise ValueError("Pickup requires a pickup location")
        if self.fulfillment_method == "delivery" and self.pickup_location_id:
            raise ValueError("Delivery cannot include a pickup location")
        if self.fulfillment_method == "pickup" and self.address is not None:
            raise ValueError("Pickup cannot include a delivery address")
        return self
