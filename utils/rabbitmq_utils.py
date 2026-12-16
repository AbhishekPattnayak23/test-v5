import os
import json
import asyncio
import logging
from typing import Any, Callable, Dict, Optional
import aio_pika
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

class RabbitMQManager:
    """
    Generalized and configurable RabbitMQ Manager for asynchronous messaging.
    Supports Publishing (Producer) and Consuming (Consumer) patterns.
    """
    
    def __init__(
        self, 
        url: Optional[str] = None, 
        exchange_name: Optional[str] = None,
        queue_name: Optional[str] = None
    ):
        self.url = url or os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/")
        self.exchange_name = exchange_name or os.getenv("RABBITMQ_EXCHANGE", "lead_nurturing_events")
        self.queue_name = queue_name or os.getenv("RABBITMQ_QUEUE", "lead_events_queue")
        
        self.connection: Optional[aio_pika.RobustConnection] = None
        self.channel: Optional[aio_pika.RobustChannel] = None
        self.exchange: Optional[aio_pika.RobustExchange] = None

    async def connect(self):
        """Establishes a robust connection and channel to RabbitMQ."""
        if not self.connection or self.connection.is_closed:
            try:
                self.connection = await aio_pika.connect_robust(self.url)
                self.channel = await self.connection.channel()
                
                # Declare Exchange (Topic type is flexible for event-driven)
                self.exchange = await self.channel.declare_exchange(
                    self.exchange_name, 
                    aio_pika.ExchangeType.TOPIC, 
                    durable=True
                )
                logger.info(f"[RabbitMQ] Connected to {self.url} | Exchange: {self.exchange_name}")
            except Exception as e:
                logger.error(f"[RabbitMQ] Connection failed: {e}")
                raise

    async def publish(self, routing_key: str, message: Dict[str, Any]):
        """
        Publishes a JSON message to the exchange with a specific routing key.
        """
        if not self.exchange:
            await self.connect()
            
        try:
            body = json.dumps(message, default=str).encode()
            await self.exchange.publish(
                aio_pika.Message(
                    body=body,
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    content_type="application/json"
                ),
                routing_key=routing_key
            )
            logger.info(f"[RabbitMQ] Published message to {routing_key}")
        except Exception as e:
            logger.error(f"[RabbitMQ] Publish failed: {e}")

    async def consume(self, routing_key: str, callback: Callable[[Dict[str, Any]], Any]):
        """
        Consumes messages from a queue bound to the exchange with a routing key.
        """
        if not self.channel:
            await self.connect()
            
        try:
            # Declare Queue
            queue = await self.channel.declare_queue(self.queue_name, durable=True)
            
            # Bind Queue to Exchange
            await queue.bind(self.exchange, routing_key=routing_key)
            
            logger.info(f"[RabbitMQ] Consuming from {self.queue_name} | Key: {routing_key}")
            
            async with queue.iterator() as queue_iter:
                async for message in queue_iter:
                    async with message.process():
                        payload = json.loads(message.body.decode())
                        logger.info(f"[RabbitMQ] Received message on {routing_key}")
                        # Execute callback (can be async or sync)
                        if asyncio.iscoroutinefunction(callback):
                            await callback(payload)
                        else:
                            callback(payload)
        except Exception as e:
            logger.error(f"[RabbitMQ] Consumption failed: {e}")

    async def close(self):
        """Gracefully closes the connection."""
        if self.connection:
            await self.connection.close()
            logger.info("[RabbitMQ] Connection closed.")


# Rabbitmqq Connector
# from __future__ import annotations

# import asyncio
# import json
# import logging
# from typing import Callable, Awaitable, Optional, Any

# import aio_pika
# from aio_pika import (
#     ExchangeType,
#     Message,
#     DeliveryMode,
#     IncomingMessage,
# )

# logger = logging.getLogger(__name__)


# class RabbitMQConnector:
#     """
#     Generalized RabbitMQ Connector
#     --------------------------------
#     Features:
#     - Async connection management
#     - Automatic reconnect
#     - Durable queues
#     - Publish messages
#     - Consume messages
#     - JSON serialization
#     - Configurable exchange/queue
#     - Production-ready structure

#     Usage:
#         rabbitmq = RabbitMQConnector(
#             host="localhost",
#             port=5672,
#             username="guest",
#             password="guest"
#         )

#         await rabbitmq.connect()

#         await rabbitmq.publish(
#             queue_name="chat_queue",
#             message={"msg": "hello"}
#         )

#         await rabbitmq.consume(
#             queue_name="chat_queue",
#             callback=handler
#         )
#     """

#     def __init__(
#         self,
#         host: str = "localhost",
#         port: int = 5672,
#         username: str = "guest",
#         password: str = "guest",
#         virtual_host: str = "/",
#         prefetch_count: int = 10,
#     ):
#         self.host = host
#         self.port = port
#         self.username = username
#         self.password = password
#         self.virtual_host = virtual_host
#         self.prefetch_count = prefetch_count

#         self.connection: Optional[aio_pika.RobustConnection] = None
#         self.channel: Optional[aio_pika.Channel] = None

#     @property
#     def amqp_url(self) -> str:
#         return (
#             f"amqp://{self.username}:{self.password}"
#             f"@{self.host}:{self.port}/{self.virtual_host}"
#         )

#     async def connect(self):
#         """
#         Create robust connection and channel.
#         """
#         try:
#             logger.info("Connecting to RabbitMQ...")

#             self.connection = await aio_pika.connect_robust(
#                 self.amqp_url
#             )

#             self.channel = await self.connection.channel()

#             await self.channel.set_qos(
#                 prefetch_count=self.prefetch_count
#             )

#             logger.info("Connected to RabbitMQ")

#         except Exception as e:
#             logger.exception("RabbitMQ connection failed")
#             raise e

#     async def close(self):
#         """
#         Close RabbitMQ connection.
#         """
#         try:
#             if self.connection:
#                 await self.connection.close()
#                 logger.info("RabbitMQ connection closed")

#         except Exception as e:
#             logger.exception("Error closing RabbitMQ connection")
#             raise e

#     async def declare_queue(
#         self,
#         queue_name: str,
#         durable: bool = True,
#     ):
#         """
#         Declare queue.
#         """
#         if not self.channel:
#             raise RuntimeError("RabbitMQ channel not initialized")

#         return await self.channel.declare_queue(
#             queue_name,
#             durable=durable,
#         )

#     async def declare_exchange(
#         self,
#         exchange_name: str,
#         exchange_type: ExchangeType = ExchangeType.DIRECT,
#         durable: bool = True,
#     ):
#         """
#         Declare exchange.
#         """
#         if not self.channel:
#             raise RuntimeError("RabbitMQ channel not initialized")

#         return await self.channel.declare_exchange(
#             exchange_name,
#             type=exchange_type,
#             durable=durable,
#         )

#     async def bind_queue(
#         self,
#         queue_name: str,
#         exchange_name: str,
#         routing_key: str,
#     ):
#         """
#         Bind queue to exchange.
#         """
#         queue = await self.declare_queue(queue_name)
#         exchange = await self.declare_exchange(exchange_name)

#         await queue.bind(exchange, routing_key)

#         logger.info(
#             f"Queue [{queue_name}] bound to "
#             f"exchange [{exchange_name}]"
#         )

#     async def publish(
#         self,
#         queue_name: str,
#         message: dict,
#         exchange_name: str = "",
#         routing_key: Optional[str] = None,
#         persistent: bool = True,
#     ):
#         """
#         Publish JSON message.
#         """
#         if not self.channel:
#             raise RuntimeError("RabbitMQ channel not initialized")

#         routing_key = routing_key or queue_name

#         body = json.dumps(message).encode()

#         msg = Message(
#             body=body,
#             delivery_mode=(
#                 DeliveryMode.PERSISTENT
#                 if persistent
#                 else DeliveryMode.NOT_PERSISTENT
#             ),
#             content_type="application/json",
#         )

#         if exchange_name:
#             exchange = await self.channel.get_exchange(
#                 exchange_name
#             )
#         else:
#             exchange = self.channel.default_exchange

#         await exchange.publish(
#             msg,
#             routing_key=routing_key,
#         )

#         logger.info(
#             f"Published message to [{routing_key}]"
#         )

#     async def consume(
#         self,
#         queue_name: str,
#         callback: Callable[[dict], Awaitable[Any]],
#         durable: bool = True,
#     ):
#         """
#         Consume messages from queue.
#         """
#         if not self.channel:
#             raise RuntimeError("RabbitMQ channel not initialized")

#         queue = await self.declare_queue(
#             queue_name,
#             durable=durable,
#         )

#         async def wrapper(message: IncomingMessage):
#             async with message.process():
#                 try:
#                     payload = json.loads(
#                         message.body.decode()
#                     )

#                     logger.info(
#                         f"Received message from "
#                         f"[{queue_name}]"
#                     )

#                     await callback(payload)

#                 except Exception as e:
#                     logger.exception(
#                         "Message processing failed"
#                     )
#                     raise e

#         await queue.consume(wrapper)

#         logger.info(
#             f"Started consuming [{queue_name}]"
#         )

#     async def health_check(self) -> bool:
#         """
#         Check RabbitMQ connection health.
#         """
#         try:
#             return (
#                 self.connection is not None
#                 and not self.connection.is_closed
#             )

#         except Exception:
#             return False



# Example usage for testing
# if __name__ == "__main__":
#     async def test():
#         logging.basicConfig(level=logging.INFO)
#         manager = RabbitMQManager()
        
#         # Test Producer
#         await manager.publish("lead.intent.updated", {"email": "test@example.com", "intent": "Bali"})
        
#         # Test Consumer (Uncomment to run loop)
#         # async def handle_event(data):
#         #     print(f"Handled: {data}")
#         # await manager.consume("lead.intent.#", handle_event)
        
#         await manager.close()

#     asyncio.run(test())
