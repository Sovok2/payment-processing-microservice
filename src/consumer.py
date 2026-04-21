import logging

from faststream import FastStream

from src.app.worker.consumer import broker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

app = FastStream(broker)
