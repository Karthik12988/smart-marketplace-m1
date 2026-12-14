"""Seeded marketplace data and the exact M1 algorithms."""

from __future__ import annotations

import csv
import hashlib
import io
import math
import random
import re
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Sequence


@dataclass(frozen=True, slots=True)
class Product:
    id: str
    title: str
    description: str
    category: str
    price: int
    stock: int
    version: int


@dataclass(frozen=True, slots=True)
class Event:
    id: str
    timestamp: str
    action: str
    user_id: str
    product_id: str


@dataclass(frozen=True, slots=True)
class Query:
    category: str = ""
    max_price: int | None = None
    in_stock: bool = False
    text: str = ""


CATALOGUE_SEED = 26_5206
PRODUCT_FIELDS = tuple(Product.__dataclass_fields__)

# Each row is authored so that the budget, category and stock boundaries can be
# inspected by hand. The expected list below is independent of the search code.
HAND_FIXTURE = (
    Product("P00001", "Aster Swift 14", "Lightweight laptop for programming with 16 GB RAM.", "Laptops", 54990, 8, 1),
    Product("P00002", "Nimbus Studio 15", "Creator laptop with dedicated graphics.", "Laptops", 74990, 5, 1),
    Product("P00003", "Aster Campus 13", "Compact laptop for programming and study.", "Laptops", 42990, 11, 1),
    Product("P00004", "Pebble ANC Headphones", "Wireless headphones with active noise cancellation.", "Audio", 6990, 14, 1),
    Product("P00005", "Vertex DevBook 14", "A 14-inch laptop with a backlit keyboard and 16 GB RAM.", "Laptops", 60000, 2, 1),
    Product("P00006", "Aster Swift 14 Reserve", "Lightweight laptop for programming with 16 GB RAM.", "Laptops", 54990, 0, 2),
    Product("P00007", "FrameView 27", "27-inch IPS monitor with a height-adjustable stand.", "Monitors", 18490, 9, 1),
    Product("P00008", "Dockside USB-C Hub", "Six-port hub for HDMI, USB and SD cards.", "Accessories", 3490, 18, 1),
    Product("P00009", "Nimbus Field 14", "Lightweight laptop with long battery life.", "Laptops", 58990, 7, 1),
    Product("P00010", "Vertex Edge 15", "Laptop with a high refresh rate and 16 GB RAM.", "Laptops", 60001, 4, 1),
    Product("P00011", "Field Vault 1 TB", "Portable 1 TB solid-state drive.", "Storage", 7290, 4, 1),
    Product("P00012", "FrameView Pro 32", "32-inch 4K monitor for colour-sensitive editing.", "Monitors", 61990, 3, 1),
    Product("P00013", "Juniper WorkBook 15", "Work laptop with a numeric keypad and a 512 GB SSD.", "Laptops", 49990, 15, 1),
    Product("P00014", "Juniper Base 14", "Entry laptop with a matte display and 8 GB RAM.", "Laptops", 38990, 0, 1),
    Product("P00015", "Pebble Desk Mini", "Compact USB-powered speakers for a desk.", "Audio", 2490, 0, 1),
    Product("P00016", "Kite Mesh Router", "Dual-band Wi-Fi router for home offices.", "Networking", 4490, 6, 1),
    Product("P00017", "Nimbus Flex 13", "Convertible touchscreen laptop with a 13-inch display.", "Laptops", 57990, 3, 2),
    Product("P00018", "Dockside USB-C Hub Travel", "Six-port hub for HDMI, USB and SD cards.", "Accessories", 3290, 6, 1),
    Product("P00019", "Field Vault 2 TB", "Portable 2 TB solid-state drive.", "Storage", 11990, 8, 1),
    Product("P00020", "Juniper KeyPad TKL", "Mechanical keyboard with tactile switches.", "Accessories", 4290, 12, 1),
)

FIXTURE_QUERY = Query(category="Laptops", max_price=60_000, in_stock=True)
FIXTURE_EXPECTED_IDS = ("P00001", "P00003", "P00005", "P00009", "P00013", "P00017")

PRODUCT_TYPES = (
    ("Laptops", "Book", ("lightweight shell for programming", "backlit keyboard for study", "dedicated graphics for editing"), 29_000, 98_000),
    ("Audio", "Sound", ("active noise cancellation", "long battery life", "clear voice calls"), 1_090, 21_000),
    ("Accessories", "Dock", ("USB-C connectivity", "a travel-size enclosure", "a spill-resistant finish"), 390, 9_500),
    ("Monitors", "View", ("a height-adjustable stand", "an IPS panel", "a high refresh rate"), 6_900, 58_000),
    ("Storage", "Vault", ("a pocket-size SSD", "hardware encryption", "fast USB transfers"), 1_290, 23_000),
    ("Networking", "Link", ("dual-band Wi-Fi", "mesh support", "gigabit Ethernet"), 1_690, 24_000),
)
BRANDS = ("Aster", "Nimbus", "Vertex", "Juniper", "Pebble", "FrameView", "Dockside", "Kite")


def load_catalogue(size: int = 1_000) -> list[Product]:
    if size < 0:
        raise ValueError("Catalogue size must be nonnegative.")
    products = list(HAND_FIXTURE[:size])
    rng = random.Random(CATALOGUE_SEED)
    weights = (32, 16, 20, 12, 12, 8)
    for index in range(len(HAND_FIXTURE) + 1, size + 1):
        category, family, features, minimum, maximum = rng.choices(PRODUCT_TYPES, weights=weights)[0]
        brand = rng.choice(BRANDS)
        title = f"{brand} {family} {index:04d}"
        feature = rng.choice(features)
        description = f"{title} with {feature}. Model {index:04d}."
        if index % 97 == 0:
            description = products[-1].description
        products.append(Product(
            f"P{index:05d}", title, description, category,
            rng.randrange(minimum, maximum, 10), rng.choice((0, 0, 2, 4, 7, 11, 16, 25)),
            rng.choice((1, 1, 1, 2, 3)),
        ))
    return products


def _text_matches(product: Product, text: str) -> bool:
    needle = text.casefold()
    return needle in product.title.casefold() or needle in product.description.casefold()


def matches(product: Product, query: Query) -> bool:
    return (
        (not query.category or product.category == query.category)
        and (query.max_price is None or product.price <= query.max_price)
        and (not query.in_stock or product.stock > 0)
        and (not query.text or _text_matches(product, query.text))
    )


def scan(products: Sequence[Product], query: Query) -> list[Product]:
    return [product for product in products if matches(product, query)]


def oracle(products: Sequence[Product], query: Query) -> list[str]:
    eligible = {product.id for product in products}
    if query.category:
        eligible.intersection_update(product.id for product in products if product.category == query.category)
    if query.max_price is not None:
        eligible.difference_update(product.id for product in products if product.price > query.max_price)
    if query.in_stock:
        eligible.difference_update(product.id for product in products if product.stock <= 0)
    if query.text:
        needle = query.text.casefold()
        searchable = (
            product.id for product in products
            if any(needle in field.casefold() for field in (product.title, product.description))
        )
        eligible.intersection_update(searchable)
    return [product.id for product in products if product.id in eligible]


def scan_trace(products: Sequence[Product], query: Query, block_size: int = 8) -> dict:
    """Count enabled scalar predicates as the reference scan short-circuits."""
    if block_size < 1:
        raise ValueError("A block must contain at least one record.")
    category_checks = price_checks = stock_checks = text_checks = 0
    steps = []
    result_ids = []
    for position, product in enumerate(products, start=1):
        outcome = "match"
        if query.category:
            category_checks += 1
            if product.category != query.category:
                outcome = "category"
        if outcome == "match" and query.max_price is not None:
            price_checks += 1
            if product.price > query.max_price:
                outcome = "price"
        if outcome == "match" and query.in_stock:
            stock_checks += 1
            if product.stock <= 0:
                outcome = "stock"
        if outcome == "match" and query.text:
            text_checks += 1
            if not _text_matches(product, query.text):
                outcome = "text"
        if outcome == "match":
            result_ids.append(product.id)
        steps.append({
            "position": position, "id": product.id, "block": (position - 1) // block_size + 1,
            "outcome": outcome, "matched": outcome == "match",
        })
    size = len(products)
    return {
        "size": size, "result_ids": result_ids, "match_count": len(result_ids),
        "category_checks": category_checks, "price_checks": price_checks,
        "stock_checks": stock_checks, "text_checks": text_checks,
        "predicate_checks": category_checks + price_checks + stock_checks + text_checks,
        "block_size": block_size, "block_reads": (size + block_size - 1) // block_size,
        "work": size, "ideal_span": int(size > 0),
        "compaction_span_bound": 2 + 2 * math.ceil(math.log2(size)) if size else 0,
        "steps": steps,
    }


def fixture_evidence() -> dict:
    expected_ids = list(FIXTURE_EXPECTED_IDS)
    observed_ids = [product.id for product in scan(HAND_FIXTURE, FIXTURE_QUERY)]
    reference_ids = oracle(HAND_FIXTURE, FIXTURE_QUERY)
    trace = scan_trace(HAND_FIXTURE, FIXTURE_QUERY)
    return {
        "products": [asdict(product) for product in HAND_FIXTURE], "query": asdict(FIXTURE_QUERY),
        "expected_ids": expected_ids, "observed_ids": observed_ids, "reference_ids": reference_ids,
        "passed": expected_ids == observed_ids == reference_ids == trace["result_ids"], "trace": trace,
    }


def make_events(products: Sequence[Product], count: int = 16, seed: int = 42) -> list[Event]:
    if count < 0 or (count and not products):
        raise ValueError("Events require a nonnegative count and an available catalogue.")
    rng = random.Random(seed)
    timestamp = datetime(2026, 1, 1, 9, tzinfo=timezone.utc)
    events = []
    for index in range(1, count + 1):
        timestamp += timedelta(seconds=rng.randint(1, 4))
        action = rng.choices(("search", "view", "purchase"), weights=(35, 55, 10))[0]
        events.append(Event(
            f"E{index:05d}", timestamp.isoformat(), action,
            f"U{rng.randint(1, 20):03d}", rng.choice(products).id,
        ))
    return events


class DoublingBuffer:
    def __init__(self) -> None:
        self._storage: list[Event | None] = [None]
        self.size = 0

    @property
    def capacity(self) -> int:
        return len(self._storage)

    def append(self, event: Event) -> int:
        copies = 0
        if self.size == self.capacity:
            replacement = [None] * (2 * self.capacity)
            for index in range(self.size):
                replacement[index] = self._storage[index]
                copies += 1
            self._storage = replacement
        self._storage[self.size] = event
        self.size += 1
        return copies

    def contents(self) -> list[Event]:
        return [event for event in self._storage if event is not None]


def event_trace(events: Sequence[Event]) -> dict:
    buffer = DoublingBuffer()
    steps = []
    total_copies = credit = potential = 0
    for event in events:
        capacity_before = buffer.capacity
        copies = buffer.append(event)
        total_copies += copies
        actual_cost = 1 + copies
        credit += 3 - actual_cost
        next_potential = max(0, 2 * buffer.size - buffer.capacity)
        amortized_cost = actual_cost + next_potential - potential
        potential = next_potential
        steps.append({
            "append": buffer.size, "event_id": event.id, "capacity_before": capacity_before,
            "capacity": buffer.capacity, "copies": copies, "total_copies": total_copies,
            "actual_cost": actual_cost, "credit": credit, "potential": potential,
            "amortized_cost": amortized_cost,
        })
    total_appends = buffer.size
    copy_bound = max(0, 2 * total_appends - 1)
    return {
        "steps": steps, "total_appends": total_appends, "total_copies": total_copies,
        "total_cost": total_appends + total_copies, "final_capacity": buffer.capacity,
        "copy_bound": copy_bound, "max_actual_cost": max((row["actual_cost"] for row in steps), default=0),
        "max_amortized_cost": max((row["amortized_cost"] for row in steps), default=0),
        "verified": (
            buffer.contents() == list(events) and total_copies == buffer.capacity - 1
            and total_copies <= copy_bound
            and all(row["credit"] >= 0 and row["amortized_cost"] <= 3 for row in steps)
        ),
    }


def duplicate_report(products: Sequence[Product], bits: int = 12, seed: int = 42) -> dict:
    """Compare all pairs within each fingerprint bucket, then test exact equality."""
    if not 1 <= bits <= 64 or not 0 <= seed < 2**64:
        raise ValueError("Use a fingerprint width from 1 to 64 bits and a 64-bit unsigned seed.")
    key = seed.to_bytes(8, "big")
    mask = (1 << bits) - 1
    buckets: dict[int, list[Product]] = defaultdict(list)
    expected_groups: dict[str, list[str]] = defaultdict(list)
    observed_groups: dict[str, list[str]] = {}
    collision_pairs = []
    collision_count = candidate_checks = exact_match_pairs = 0
    for product in products:
        expected_groups[product.description].append(product.id)
        digest = hashlib.blake2b(product.description.encode("utf-8"), digest_size=8, key=key).digest()
        fingerprint = int.from_bytes(digest, "big") & mask
        bucket = buckets[fingerprint]
        for previous in bucket:
            candidate_checks += 1
            if previous.description == product.description:
                exact_match_pairs += 1
                group = observed_groups.setdefault(product.description, [previous.id])
                if group[-1] != product.id:
                    group.append(product.id)
            else:
                collision_count += 1
                if len(collision_pairs) < 50:
                    collision_pairs.append({
                        "fingerprint": fingerprint, "left_id": previous.id, "right_id": product.id,
                        "left_description": previous.description, "right_description": product.description,
                    })
        bucket.append(product)
    size = len(products)
    independent_groups = {text: ids for text, ids in expected_groups.items() if len(ids) > 1}
    reference_pair_matches = sum(math.comb(len(ids), 2) for ids in independent_groups.values())
    return {
        "bits": bits, "seed": seed, "product_count": size, "candidate_checks": candidate_checks,
        "naive_checks": math.comb(size, 2), "collision_count": collision_count,
        "collision_pairs": collision_pairs, "exact_match_pairs": exact_match_pairs,
        "duplicate_groups": [{"description": description, "ids": ids} for description, ids in observed_groups.items()],
        "verified": observed_groups == independent_groups and exact_match_pairs == reference_pair_matches,
    }


def collision_demo() -> dict:
    # Four distinct descriptions into two buckets guarantee an unequal collision.
    products = (HAND_FIXTURE[0], HAND_FIXTURE[1], HAND_FIXTURE[2], HAND_FIXTURE[3], HAND_FIXTURE[5])
    result = duplicate_report(products, bits=1)
    naive_checks = naive_matches = 0
    for position, left in enumerate(products):
        for right in products[position + 1:]:
            naive_checks += 1
            naive_matches += left.description == right.description
    result["products"] = [asdict(product) for product in products]
    result["verified"] = (
        result["verified"] and result["naive_checks"] == naive_checks
        and result["exact_match_pairs"] == naive_matches == 1 and result["collision_count"] > 0
    )
    return result


def catalogue_csv(products: Sequence[Product]) -> str:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=PRODUCT_FIELDS)
    writer.writeheader()
    writer.writerows(asdict(product) for product in products)
    return output.getvalue()


def _integer_field(value: str, field: str, line: int, minimum: int) -> int:
    raw = value.strip()
    if not re.fullmatch(r"[0-9]{1,12}", raw) or int(raw) < minimum:
        raise ValueError(f"Line {line}: {field} must be a whole number from {minimum} to 999999999999.")
    return int(raw)


def parse_catalogue_csv(text: str, *, membership=None) -> list[Product]:
    reader = csv.DictReader(io.StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    products = []
    used_ids = set()
    try:
        fields = reader.fieldnames or []
        if len(fields) != len(PRODUCT_FIELDS) or set(fields) != set(PRODUCT_FIELDS):
            raise ValueError("CSV header must contain id, title, description, category, price, stock and version once each.")
        for row in reader:
            line = reader.line_num
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"Line {line}: expected exactly seven fields.")
            product_id, title, category = (row[field].strip() for field in ("id", "title", "category"))
            description = row["description"]
            if not all((product_id, title, category, description.strip())):
                raise ValueError(f"Line {line}: id, title, description and category are required.")
            if (membership is None or product_id in membership) and product_id in used_ids:
                raise ValueError(f"Line {line}: repeated product ID {product_id!r}.")
            used_ids.add(product_id)
            if membership is not None:
                membership.add(product_id)
            products.append(Product(
                product_id, title, description, category,
                _integer_field(row["price"], "price", line, 0),
                _integer_field(row["stock"], "stock", line, 0),
                _integer_field(row["version"], "version", line, 1),
            ))
    except csv.Error as exc:
        raise ValueError(f"Invalid CSV near line {reader.line_num}: {exc}.") from exc
    if not products:
        raise ValueError("The CSV must contain at least one product.")
    return products
