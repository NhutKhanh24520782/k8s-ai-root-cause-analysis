"""
scripts/data_collection/traffic_generator.py

Continuous synthetic traffic generator for AIOps Prometheus metrics collection.
<<<<<<< HEAD
Sends simulated user traffic through the API Gateway (or directly to microservices)
so that Prometheus records realistic, dynamic metrics during baseline and fault injection periods.
=======
Sends simulated user traffic through the current Hipster Shop frontend entry point
so that Prometheus records realistic metrics during baseline and fault injection periods.
>>>>>>> main

Usage:
    # Run continuous traffic at 5 requests/sec for 300 seconds
    python scripts/data_collection/traffic_generator.py --rate 5 --duration 300

<<<<<<< HEAD
    # Target custom API gateway URL
    python scripts/data_collection/traffic_generator.py --gateway http://localhost:8000 --rate 10
"""

import argparse
import random
import sys
import time
import urllib.error
import urllib.request
import json

ITEMS = [
    "MacBook Pro 16",
    "iPhone 15 Pro",
    "Sony WH-1000XM5",
    "Mechanical Keyboard",
    "Gaming Mouse",
    "4K Monitor",
    "Running Shoes",
    "Smart Watch",
]


def send_traffic_step(gateway_url: str) -> bool:
    gateway_url = gateway_url.rstrip("/")
    item = random.choice(ITEMS)
    qty = random.randint(1, 4)

    # 1. Create Order
    order_data = json.dumps({"item_name": item, "quantity": qty}).encode("utf-8")
    order_req = urllib.request.Request(
        f"{gateway_url}/orders",
        data=order_data,
        headers={"Content-Type": "application/json", "User-Agent": "AIOps-TrafficGen/1.0"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(order_req, timeout=8) as resp:
            if resp.status not in (200, 201):
                return False
            order_res = json.loads(resp.read().decode("utf-8"))
            order_id = order_res.get("order_id")

        if not order_id:
            return False

        # 2. Process Payment for this order
        payment_amount = round(random.uniform(25.0, 450.0), 2)
        payment_data = json.dumps({
            "order_id": order_id,
            "amount": payment_amount,
            "currency": "USD",
        }).encode("utf-8")

        payment_req = urllib.request.Request(
            f"{gateway_url}/payments",
            data=payment_data,
            headers={"Content-Type": "application/json", "User-Agent": "AIOps-TrafficGen/1.0"},
            method="POST",
        )

        with urllib.request.urlopen(payment_req, timeout=8) as p_resp:
            return p_resp.status in (200, 201)

    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return False


def run_traffic_generator(gateway_url: str, rate: float, duration: int):
    print("=" * 60)
    print("AIOps Traffic Generator Started")
    print(f"Target Gateway: {gateway_url}")
=======
    # Target a custom frontend URL
    python scripts/data_collection/traffic_generator.py --frontend http://localhost:8080 --rate 10
"""

import argparse
import http.cookiejar
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request

PRODUCT_IDS = [
    "0PUK6V6EV0",
    "1YMWWN1N4O",
    "2ZYFJ3GM2N",
    "66VCHSJNUP",
    "6E92ZMYYFZ",
    "9SIQT8TOJO",
    "L9ECAV7KIM",
    "LS4PSXUNUM",
    "OLJCESPC7Z",
]

CURRENCIES = ["EUR", "USD", "JPY", "CAD", "GBP", "TRY"]


def _request(
    opener: urllib.request.OpenerDirector,
    frontend_url: str,
    path: str,
    data: dict | None = None,
    timeout: int = 8,
) -> bool:
    encoded_data = None
    headers = {"User-Agent": "AIOps-TrafficGen/1.0"}
    if data is not None:
        encoded_data = urllib.parse.urlencode(data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    request = urllib.request.Request(
        f"{frontend_url.rstrip('/')}{path}",
        data=encoded_data,
        headers=headers,
    )
    try:
        with opener.open(request, timeout=timeout) as response:
            response.read()
            return 200 <= response.status < 400
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError):
        return False


def send_traffic_step(
    frontend_url: str,
    opener: urllib.request.OpenerDirector | None = None,
) -> bool:
    """Send one realistic frontend workflow operation."""
    if opener is None:
        cookie_jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(cookie_jar)
        )

    action = random.choices(
        ["index", "currency", "product", "add_cart", "view_cart", "checkout"],
        weights=[1, 2, 10, 3, 3, 1],
        k=1,
    )[0]

    if action == "index":
        return _request(opener, frontend_url, "/")
    if action == "currency":
        return _request(
            opener,
            frontend_url,
            "/setCurrency",
            {"currency_code": random.choice(CURRENCIES)},
        )
    if action == "product":
        return _request(
            opener,
            frontend_url,
            f"/product/{random.choice(PRODUCT_IDS)}",
        )
    if action == "add_cart":
        product_id = random.choice(PRODUCT_IDS)
        if not _request(opener, frontend_url, f"/product/{product_id}"):
            return False
        return _request(
            opener,
            frontend_url,
            "/cart",
            {"product_id": product_id, "quantity": random.randint(1, 10)},
        )
    if action == "view_cart":
        return _request(opener, frontend_url, "/cart")

    product_id = random.choice(PRODUCT_IDS)
    if not _request(
        opener,
        frontend_url,
        "/cart",
        {"product_id": product_id, "quantity": random.randint(1, 10)},
    ):
        return False

    current_year = time.localtime().tm_year + 1
    checkout_data = {
        "email": f"traffic.{random.randint(1000, 9999)}@example.com",
        "street_address": f"{random.randint(1, 999)} Test Street",
        "zip_code": f"{random.randint(10000, 99999)}",
        "city": "Test City",
        "state": "CA",
        "country": "United States",
        "credit_card_number": "4111111111111111",
        "credit_card_expiration_month": random.randint(1, 12),
        "credit_card_expiration_year": random.randint(current_year, current_year + 10),
        "credit_card_cvv": f"{random.randint(100, 999)}",
    }
    return _request(
        opener,
        frontend_url,
        "/cart/checkout",
        checkout_data,
    )


def run_traffic_generator(frontend_url: str, rate: float, duration: int):
    print("=" * 60)
    print("AIOps Traffic Generator Started")
    print(f"Target Frontend: {frontend_url}")
>>>>>>> main
    print(f"Rate: {rate} req/s | Duration: {'Infinite' if duration <= 0 else f'{duration}s'}")
    print("=" * 60)

    interval = 1.0 / max(rate, 0.1)
    start_time = time.time()
    total_sent = 0
    success_count = 0
    fail_count = 0
<<<<<<< HEAD
=======
    cookie_jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cookie_jar)
    )
>>>>>>> main

    try:
        while True:
            if duration > 0 and (time.time() - start_time) >= duration:
                break

<<<<<<< HEAD
            ok = send_traffic_step(gateway_url)
=======
            ok = send_traffic_step(frontend_url, opener)
>>>>>>> main
            total_sent += 1
            if ok:
                success_count += 1
            else:
                fail_count += 1

            if total_sent % 10 == 0:
                elapsed = round(time.time() - start_time, 1)
                print(f"[TrafficGen] Elapsed: {elapsed}s | Sent: {total_sent} | Success: {success_count} | Errors: {fail_count}")

            time.sleep(interval)

    except KeyboardInterrupt:
        print("\n[TrafficGen] Interrupted by user.")

    print(f"[TrafficGen] Finished. Total: {total_sent}, Success: {success_count}, Errors: {fail_count}")


def main():
<<<<<<< HEAD
    parser = argparse.ArgumentParser(description="Synthetic traffic generator for microservices.")
    parser.add_argument("--gateway", default="http://localhost:8000", help="API Gateway URL")
=======
    parser = argparse.ArgumentParser(
        description="Synthetic traffic generator for the Hipster Shop frontend."
    )
    default_frontend = (
        os.getenv("FRONTEND_URL")
        or os.getenv("GATEWAY_URL")
        or "http://localhost:8080"
    )
    parser.add_argument(
        "--frontend",
        "--gateway",
        dest="frontend",
        default=default_frontend,
        help="Frontend base URL (default: %(default)s)",
    )
>>>>>>> main
    parser.add_argument("--rate", type=float, default=5.0, help="Target requests per second")
    parser.add_argument("--duration", type=int, default=0, help="Duration in seconds (0 = run forever)")
    args = parser.parse_args()

<<<<<<< HEAD
    run_traffic_generator(args.gateway, args.rate, args.duration)
=======
    run_traffic_generator(args.frontend, args.rate, args.duration)
>>>>>>> main


if __name__ == "__main__":
    main()
