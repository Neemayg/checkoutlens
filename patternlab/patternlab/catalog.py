"""Fictional catalogue. No real brands, products or sellers."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    category: str
    price_paise: int
    description: str


PRODUCTS: tuple[Product, ...] = (
    Product("pl-tshirt-01", "Cotton crew T-shirt", "Clothing", 49_900,
            "Plain cotton T-shirt, regular fit."),
    Product("pl-kurta-01", "Cotton kurta", "Clothing", 99_900,
            "Straight-cut cotton kurta for everyday wear."),
    Product("pl-shoes-01", "Running shoes", "Footwear", 349_900,
            "Lightweight running shoes with a cushioned sole."),
    Product("pl-bottle-01", "Steel water bottle (1 L)", "Home", 64_900,
            "Insulated stainless-steel bottle."),
    Product("pl-cooker-01", "Pressure cooker (5 L)", "Kitchen", 245_000,
            "Aluminium pressure cooker with a safety valve."),
    Product("pl-rice-01", "Basmati rice (5 kg)", "Grocery", 89_900,
            "Long-grain basmati rice."),
    Product("pl-notebook-01", "Notebook pack (5)", "Stationery", 19_900,
            "Five ruled A5 notebooks."),
    Product("pl-lamp-01", "LED desk lamp", "Home", 129_900,
            "Adjustable desk lamp with three brightness levels."),
    Product("pl-backpack-01", "Laptop backpack", "Bags", 199_900,
            "Water-resistant backpack with a padded laptop sleeve."),
    Product("pl-earbuds-01", "Wireless earbuds", "Electronics", 149_900,
            "Bluetooth earbuds with a charging case."),
    Product("pl-watch-01", "Fitness smartwatch", "Electronics", 1_299_900,
            "Smartwatch with step and heart-rate tracking."),
    Product("pl-laptop-01", "14-inch laptop", "Electronics", 10_480_000,
            "14-inch laptop, 16 GB RAM, 512 GB SSD."),
)

BY_SKU: dict[str, Product] = {p.sku: p for p in PRODUCTS}
