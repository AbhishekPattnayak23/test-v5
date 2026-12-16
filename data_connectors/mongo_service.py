import os
import logging
import pymongo
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from motor.motor_asyncio import AsyncIOMotorClient
from bson.objectid import ObjectId
from typing import Any, Dict, List, Optional, Union
from dotenv import load_dotenv

load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class MongoDBService:
    _instances = {}
    client: pymongo.MongoClient
    db: pymongo.database.Database

    def __new__(cls, uri: str, db_name: str):
        key = (uri, db_name)
        if key not in cls._instances:
            instance = super(MongoDBService, cls).__new__(cls)
            try:
                # Optimized for Azure Cosmos DB (handling SSL handshake/connection quirks)
                instance.client = MongoClient(
                    uri,
                    maxPoolSize=50,
                    minPoolSize=10,
                    serverSelectionTimeoutMS=10000,
                    connectTimeoutMS=30000,  # Increased for slow handshakes
                    heartbeatFrequencyMS=10000,
                    tls=True,
                    retryWrites=False  # Recommended for Cosmos DB
                )
                instance.db = instance.client[db_name]
                # Verify connection once at creation
                instance.client.admin.command('ping')
                logger.info(f"Successfully established new MongoDB connection pool for DB: {db_name}")
                cls._instances[key] = instance
            except PyMongoError as e:
                logger.error(f"Failed to connect to MongoDB: {e}")
                raise
        return cls._instances[key]

    def __init__(self, uri: str, db_name: str):
        # Initialization logic is handled in __new__ for singleton behavior
        pass

    # def init(cls):
    #     if cls._client is None:
    #         cls._client = MongoClient(os.getenv("MONGO_URI"))
    #         cls._db = cls._client[os.getenv("MONGO_DB_NAME")]

    # ------------------ Document Operations ------------------

    def insert_one(self, collection_name: str, document: Dict[str, Any]) -> Optional[str]:
        """
        Insert a single document into a collection.
        """
        try:
            collection = self.db[collection_name]
            result = collection.insert_one(document)
            logger.info(f"Document inserted with ID: {result.inserted_id}")
            return str(result.inserted_id)
        except PyMongoError as e:
            logger.error(f"Error inserting document: {e}")
            return None

    def insert_many(self, collection_name: str, documents: List[Dict[str, Any]]) -> List[str]:
        """
        Insert multiple documents into a collection.
        """
        try:
            collection = self.db[collection_name]
            result = collection.insert_many(documents)
            logger.info(f"{len(result.inserted_ids)} documents inserted.")
            return [str(uid) for uid in result.inserted_ids]
        except PyMongoError as e:
            logger.error(f"Error inserting documents: {e}")
            return []

    def find_one(self, collection_name: str, query: Dict[str, Any], projection: Optional[Dict[str, int]] = None, sort: Optional[List[tuple]] = None) -> Optional[Dict[str, Any]]:
        """
        Find a single document matching the query.
        Falls back to in-memory sorting if server-side sorting fails (e.g., missing index in Cosmos DB).
        """
        try:
            collection = self.db[collection_name]
            if sort:
                try:
                    document = collection.find_one(query, projection, sort=sort)
                except PyMongoError as e:
                    logger.warning(f"Server-side sort failed, attempting in-memory sort: {e}")
                    # Fetch all matches and sort in Python
                    cursor = collection.find(query, projection)
                    results = list(cursor)
                    if not results:
                        return None
                    
                    # Apply each sort key
                    for key, direction in reversed(sort):
                        results.sort(key=lambda x: x.get(key), reverse=(direction == pymongo.DESCENDING))
                    
                    document = results[0]
            else:
                document = collection.find_one(query, projection)
            return document
        except PyMongoError as e:
            logger.error(f"Error finding document: {e}")
            return None

    def find(self, collection_name: str, query: Dict[str, Any] = {}, projection: Optional[Dict[str, int]] = None, sort: Optional[List[tuple]] = None, limit: int = 0) -> List[Dict[str, Any]]:
        """
        Find multiple documents matching the query.
        Falls back to in-memory sorting if server-side sorting fails.
        """
        try:
            collection = self.db[collection_name]
            
            try:
                cursor = collection.find(query, projection)
                if sort:
                    cursor = cursor.sort(sort)
                if limit > 0:
                    cursor = cursor.limit(limit)
                return list(cursor)
            except PyMongoError as e:
                if sort:
                    logger.warning(f"Server-side sort failed, attempting in-memory sort: {e}")
                    cursor = collection.find(query, projection)
                    results = list(cursor)
                    
                    # Apply each sort key
                    for key, direction in reversed(sort):
                        results.sort(key=lambda x: x.get(key) if x.get(key) is not None else "", reverse=(direction == pymongo.DESCENDING))
                    
                    if limit > 0:
                        results = results[:limit]
                    return results
                else:
                    raise e
        except PyMongoError as e:
            logger.error(f"Error finding documents: {e}")
            return []

    def update_one(self, collection_name: str, query: Dict[str, Any], update_data: Dict[str, Any], upsert: bool = False) -> int:
        """
        Update a single document matching the query.
        """
        try:
            collection = self.db[collection_name]
            # Ensure update_data has atomic operators, defaulting to $set if not present
            if not any(k.startswith('$') for k in update_data.keys()):
                update_data = {'$set': update_data}
                
            result = collection.update_one(query, update_data, upsert)
            logger.info(f"Matched {result.matched_count} documents and modified {result.modified_count} documents | UpsertedId {result.upserted_id}.")
            return result.modified_count
        except PyMongoError as e:
            logger.error(f"Error updating document: {e}")
            return 0

    def update_many(self, collection_name: str, query: Dict[str, Any], update_data: Dict[str, Any]) -> int:
        """
        Update multiple documents matching the query.
        """
        try:
            collection = self.db[collection_name]
            if not any(k.startswith('$') for k in update_data.keys()):
                update_data = {'$set': update_data}

            result = collection.update_many(query, update_data)
            logger.info(f"Matched {result.matched_count} documents and modified {result.modified_count} documents.")
            return result.modified_count
        except PyMongoError as e:
            logger.error(f"Error updating documents: {e}")
            return 0

    def delete_one(self, collection_name: str, query: Dict[str, Any]) -> int:
        """
        Delete a single document matching the query.
        """
        try:
            collection = self.db[collection_name]
            result = collection.delete_one(query)
            logger.info(f"Deleted {result.deleted_count} document.")
            return result.deleted_count
        except PyMongoError as e:
            logger.error(f"Error deleting document: {e}")
            return 0

    def delete_many(self, collection_name: str, query: Dict[str, Any]) -> int:
        """
        Delete multiple documents matching the query.
        """
        try:
            collection = self.db[collection_name]
            result = collection.delete_many(query)
            logger.info(f"Deleted {result.deleted_count} documents.")
            return result.deleted_count
        except PyMongoError as e:
            logger.error(f"Error deleting documents: {e}")
            return 0

    # ------------------ Collection Operations ------------------

    def create_collection(self, collection_name: str) -> bool:
        """
        Create a new collection explicitly.
        """
        try:
            self.db.create_collection(collection_name)
            logger.info(f"Collection '{collection_name}' created successfully.")
            return True
        except PyMongoError as e:
            logger.error(f"Error creating collection: {e}")
            return False

    def drop_collection(self, collection_name: str) -> bool:
        """
        Drop an existing collection.
        """
        try:
            self.db.drop_collection(collection_name)
            logger.info(f"Collection '{collection_name}' dropped successfully.")
            return True
        except PyMongoError as e:
            logger.error(f"Error dropping collection: {e}")
            return False

    def create_index(self, collection_name: str, keys: List[tuple], unique: bool = False) -> str:
        """
        Create an index on a collection.
        """
        try:
            collection = self.db[collection_name]
            index_name = collection.create_index(keys, unique=unique)
            logger.info(f"Index '{index_name}' created on collection '{collection_name}'.")
            return index_name
        except PyMongoError as e:
            logger.error(f"Error creating index: {e}")
            return ""

    def list_collections(self) -> List[str]:
        """
        List all collection names in the database.
        """
        try:
            return self.db.list_collection_names()
        except PyMongoError as e:
            logger.error(f"Error listing collections: {e}")
            return []

class AsyncMongoDBService:
    _instances = {}
    client: AsyncIOMotorClient
    db: Any

    def __new__(cls, uri: str, db_name: str):
        key = (uri, db_name)
        if key not in cls._instances:
            instance = super(AsyncMongoDBService, cls).__new__(cls)
            try:
                instance.client = AsyncIOMotorClient(
                    uri,
                    maxPoolSize=50,
                    minPoolSize=10,
                    serverSelectionTimeoutMS=10000,
                    connectTimeoutMS=30000,
                    heartbeatFrequencyMS=10000,
                    tls=True,
                    retryWrites=False
                )
                instance.db = instance.client[db_name]
                logger.info(f"Successfully established new Async MongoDB connection pool for DB: {db_name}")
                cls._instances[key] = instance
            except Exception as e:
                logger.error(f"Failed to connect to Async MongoDB: {e}")
                raise
        return cls._instances[key]

    def __init__(self, uri: str, db_name: str):
        pass

    async def aggregate(self, collection_name: str, pipeline: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        try:
            collection = self.db[collection_name]
            cursor = collection.aggregate(pipeline)
            return await cursor.to_list(length=None)
        except Exception as e:
            logger.error(f"Error in async aggregation on '{collection_name}': {e}")
            return []

    async def find(self, collection_name: str, query: Dict[str, Any] = {}, projection: Optional[Dict[str, int]] = None, sort: Optional[List[tuple]] = None, limit: int = 0) -> List[Dict[str, Any]]:
        try:
            collection = self.db[collection_name]
            cursor = collection.find(query, projection)
            if sort:
                cursor = cursor.sort(sort)
            if limit > 0:
                cursor = cursor.limit(limit)
            return await cursor.to_list(length=None)
        except Exception as e:
            logger.error(f"Error in async find on '{collection_name}': {e}")
            return []

    async def find_one(self, collection_name: str, query: Dict[str, Any], projection: Optional[Dict[str, int]] = None) -> Optional[Dict[str, Any]]:
        try:
            collection = self.db[collection_name]
            return await collection.find_one(query, projection)
        except Exception as e:
            logger.error(f"Error in async find_one on '{collection_name}': {e}")
            return None

    async def delete_many(self, collection_name: str, query: Dict[str, Any]):
        try:
            collection = self.db[collection_name]
            return await collection.delete_many(query)
        except Exception as e:
            logger.error(f"Error in async delete_many on '{collection_name}': {e}")
            raise

