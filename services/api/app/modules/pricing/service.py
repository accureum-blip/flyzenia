from app.core.db import UnitOfWork
from app.modules.pricing.engine import FxTable, PriceBreakdown, PricingInput, PricingRule, price
from app.modules.sales.context import SalesContext
from app.suppliers.base import SupplierOffer
from app.suppliers.products import ProductOffer


async def load_rules(uow: UnitOfWork, ctx: SalesContext, product: str = "flight") -> list[PricingRule]:
    async with uow.system():
        rows = (await uow.execute(
            """
            select id, name, kind::text as kind, sales_channel::text as sales_channel, tenant_id, conditions,
                   percent, fixed_amount, currency, per_passenger, priority, effective_from,
                   pricing_profile_id, partner_id
            from public.pricing_rules
            where is_active and product = :product
              and effective_from <= now() and (effective_to is null or effective_to > now())
              and (sales_channel is null or sales_channel::text = :channel)
              and (tenant_id is null or tenant_id = :tenant)
              and (pricing_profile_id is null or pricing_profile_id = :profile)
              and (partner_id is null or partner_id = :partner)
            """,
            {"product": product, "channel": ctx.channel, "tenant": ctx.tenant_id,
             "profile": ctx.pricing_profile_id, "partner": ctx.partner_id},
        )).mappings().all()
    return [PricingRule(**r) for r in rows]


async def load_fx(uow: UnitOfWork, currencies: set[str], quote: str) -> FxTable:
    """Latest rate from each currency into the selling currency."""
    bases = sorted(c for c in currencies if c != quote)
    if not bases:
        return {}
    async with uow.system():
        rows = (await uow.execute(
            """
            select distinct on (base) base, quote, rate, source
            from public.fx_rates
            where quote = :quote and base = any(:bases) and valid_from <= now()
            order by base, valid_from desc
            """,
            {"quote": quote, "bases": bases},
        )).all()
    return {(r.base, r.quote): (r.rate, r.source) for r in rows}


class Pricer:
    """Prices many offers for one sales context with a single rules/FX load."""

    def __init__(self, ctx: SalesContext, rules: list[PricingRule], fx: FxTable) -> None:
        self.ctx, self.rules, self.fx = ctx, rules, fx

    @classmethod
    async def for_context(cls, uow: UnitOfWork, ctx: SalesContext, supplier_currencies: set[str],
                          product: str = "flight") -> "Pricer":
        rules = await load_rules(uow, ctx, product)
        fx = await load_fx(uow, supplier_currencies | {r.currency for r in rules} | {t.currency for t in ctx.resellers},
                           ctx.currency)
        return cls(ctx, rules, fx)

    def price_offer(self, offer: SupplierOffer) -> PriceBreakdown:
        first = offer.journeys[0]
        return price(
            PricingInput(
                supplier_amount=offer.total_amount, supplier_taxes=offer.taxes_amount,
                supplier_currency=offer.currency, selling_currency=self.ctx.currency,
                passengers=sum(offer.passengers.values()), channel=self.ctx.channel, tenant_id=self.ctx.tenant_id,
                origin=first.origin, destination=first.destination, provider_code=offer.provider_code,
                cabin=first.segments[0].cabin, carrier=offer.validating_carrier, fare_brand=offer.fare.brand,
                partner_id=self.ctx.partner_id, pricing_profile_id=self.ctx.pricing_profile_id,
                resellers=self.ctx.resellers,
            ),
            self.rules, self.fx,
        )

    def price_product(self, offer: ProductOffer) -> PriceBreakdown:
        """Hotels, cars and cruises: the same engine with the product's own rules. The place is both origin and
        destination (so route conditions match the city or port), "per passenger" means per guest, and the
        category stands in for the cabin."""
        return price(
            PricingInput(
                supplier_amount=offer.total_amount, supplier_taxes=offer.taxes_amount,
                supplier_currency=offer.currency, selling_currency=self.ctx.currency,
                passengers=max(offer.guest_count, 1), channel=self.ctx.channel, tenant_id=self.ctx.tenant_id,
                origin=offer.location, destination=offer.drop_off, provider_code=offer.provider_code,
                cabin=offer.category, partner_id=self.ctx.partner_id, pricing_profile_id=self.ctx.pricing_profile_id,
                resellers=self.ctx.resellers,
            ),
            self.rules, self.fx,
        )
