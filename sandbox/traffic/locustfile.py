import random

from locust import HttpUser, between, task

IN_STOCK_ITEMS = [1, 2, 4, 5, 6]


class Shopper(HttpUser):
    # Each simulated customer pauses 0.5-1.5 s between actions
    wait_time = between(0.5, 1.5)

    def checkout(self, item_id, quantity, amount, expected_statuses, name):
        with self.client.post(
            "/checkout",
            json={"item_id": item_id, "quantity": quantity, "amount": amount},
            name=name,
            catch_response=True,
        ) as response:
            if response.status_code in expected_statuses:
                response.success()
            else:
                response.failure(
                    f"unexpected {response.status_code}: {response.text[:100]}"
                )

    @task(90)
    def buy_available_item(self):
        self.checkout(
            random.choice(IN_STOCK_ITEMS),
            random.randint(1, 2),
            round(random.uniform(10, 200), 2),
            {200},
            "checkout: in stock",
        )

    @task(7)
    def buy_out_of_stock_item(self):
        self.checkout(3, 1, 50.0, {409}, "checkout: out of stock")

    @task(3)
    def buy_unknown_item(self):
        self.checkout(random.randint(100, 999), 1, 20.0, {404}, "checkout: unknown item")