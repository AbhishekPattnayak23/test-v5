import logging
import threading
import json
from typing import Optional, Any, Dict
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

logger = logging.getLogger(__name__)

class CacheStrategy:
    """Base interface for caching strategies."""
    def get(self, key: str) -> Optional[Any]: raise NotImplementedError()
    def set(self, key: str, value: Any, ttl: Optional[int] = None): raise NotImplementedError()
    def delete(self, key: str): raise NotImplementedError()
    def clear(self): raise NotImplementedError()

class InMemoryStrategy(CacheStrategy):
    """Simple thread-safe in-memory cache using a dictionary."""
    def __init__(self):
        self._data = {}
        self._lock = threading.Lock()
        logger.info("Using InMemory Cache Strategy")

    def get(self, key: str):
        with self._lock:
            return self._data.get(key)

    def set(self, key: str, value: Any, ttl: Optional[int] = None):
        # Note: TTL not implemented for simple dict version for simplicity, 
        # but could be added with timestamps if needed.
        with self._lock:
            self._data[key] = value

    def delete(self, key: str):
        with self._lock:
            self._data.pop(key, None)
    
    def clear(self):
        with self._lock:
            self._data.clear()

class RedisStrategy(CacheStrategy):
    """Redis-backed cache strategy for production use."""
    def __init__(self, host='localhost', port=6379, db=0, password=None):
        try:
            import redis
            self.client = redis.Redis(
                host=host, 
                port=port, 
                db=db, 
                password=password, 
                decode_responses=True
            )
            self.client.ping()
            logger.info(f"Connected to Redis at {host}:{port}")
        except ImportError:
            logger.error("redis-py not installed. Run 'pip install redis'")
            raise
        except Exception as e:
            logger.error(f"Could not connect to Redis: {e}")
            raise

    def get(self, key: str):
        val = self.client.get(key)
        if val:
            # Try JSON first
            try:
                if isinstance(val, (str, bytes)) and (val.startswith('{') or val.startswith('[')):
                    return json.loads(val)
            except (json.JSONDecodeError, TypeError):
                pass
            
            # Try Pickle fallback
            try:
                import pickle
                # Redis returns bytes if decode_responses=False, but here it's True.
                # Pickle expects bytes, so we might need to encode if it's a string.
                pickled_val = val.encode('latin1') if isinstance(val, str) else val
                return pickle.loads(pickled_val)
            except Exception:
                return val
        return None

    def set(self, key: str, value: Any, ttl: Optional[int] = 3600):
        # Auto-serialize dicts/lists to JSON for Redis
        if isinstance(value, (dict, list)):
            try:
                val = json.dumps(value)
            except (TypeError, ValueError):
                import pickle
                val = pickle.dumps(value).decode('latin1')
        elif not isinstance(value, (str, int, float, bool, type(None))):
            # Complex object, use pickle
            import pickle
            val = pickle.dumps(value).decode('latin1')
        else:
            val = value
            
        self.client.set(key, val, ex=ttl)

    def delete(self, key: str):
        self.client.delete(key)
    
    def clear(self):
        self.client.flushdb()

class LeadStateManager:
    """
    Global Singleton Cache Manager. 
    Handles only caching logic (In-Memory or Redis).
    MongoDB operations should be handled externally by the tools or services.
    """
    _instance = None
    _lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        with cls._lock:
            if cls._instance is None:
                cls._instance = super(LeadStateManager, cls).__new__(cls)
                cls._instance._initialized = False
            return cls._instance

    def __init__(self, use_redis: Optional[bool] = None, redis_config: Optional[Dict] = None):
        if getattr(self, '_initialized', False):
            return
        
        import os
        # Try to use Redis by default unless explicitly disabled
        should_try_redis = use_redis if use_redis is not None else os.getenv("USE_REDIS", "true").lower() == "true"
        
        if should_try_redis:
            try:
                config = redis_config or {
                    'host': os.getenv('REDIS_HOST', 'localhost'),
                    'port': int(os.getenv('REDIS_PORT', 6379)),
                    'db': int(os.getenv('REDIS_DB', 0)),
                    'password': os.getenv('REDIS_PASSWORD', None)
                }
                self.cache = RedisStrategy(**config)
                self.use_redis = True
            except Exception as e:
                logger.warning(f"Falling back to InMemory cache due to Redis error: {e}")
                self.cache = InMemoryStrategy()
                self.use_redis = False
        else:
            self.cache = InMemoryStrategy()
            self.use_redis = False
            
        self._initialized = True
        self._local_cache = {}
        self._local_lock = threading.Lock()
        logger.info(f"LeadStateManager initialized (Redis={self.use_redis})")

    def get(self, key: str) -> Optional[Any]:
        """Retrieve a value from cache (Check Local first, then Strategy)."""
        # 1. Check local cache first (for non-serializable objects)
        with self._local_lock:
            if key in self._local_cache:
                return self._local_cache[key]
        
        # 2. Check strategy (Redis or InMemory)
        return self.cache.get(key)

    def set(self, key: str, value: Any, ttl: Optional[int] = 3600, local_only: bool = False):
        """
        Store a value in cache.
        If local_only=True or serialization fails, it stays in local memory.
        """
        if local_only:
            with self._local_lock:
                self._local_cache[key] = value
                return

        try:
            self.cache.set(key, value, ttl=ttl)
        except (TypeError, Exception) as e:
            # Fallback to local cache if serialization (pickle/json) fails
            logger.warning(f"Failed to cache '{key}' in {type(self.cache).__name__}: {e}. Falling back to local memory.")
            with self._local_lock:
                self._local_cache[key] = value

    def delete(self, key: str):
        """Remove a value from both caches."""
        with self._local_lock:
            self._local_cache.pop(key, None)
        self.cache.delete(key)

    def clear(self):
        """Clear both caches."""
        with self._local_lock:
            self._local_cache.clear()
        self.cache.clear()

    # Helper for tool naming consistency
    def get_lead_state(self, email: str) -> Optional[Dict]:
        cache_key = f"lead_state:{email}"
        state = self.get(cache_key)
        if state:
            logger.info(f"[LeadStateManager] Cache HIT for {email}")
        else:
            logger.info(f"[LeadStateManager] Cache MISS for {email}")
        return state

    def set_lead_state(self, email: str, state: Dict, ttl: int = 3600):
        logger.info(f"[LeadStateManager] Setting cache for {email}")
        self.set(f"lead_state:{email}", state, ttl=ttl)

    def update_lead_state(self, email: str, updates: Dict):
        """Partially update the existing cached state."""
        cache_key = f"lead_state:{email}"
        current_state = self.get(cache_key)
        if current_state and isinstance(current_state, dict):
            current_state.update(updates)
            self.set(cache_key, current_state)
            logger.info(f"[LeadStateManager] Cache UPDATED for {email}")
        else:
            logger.info(f"[LeadStateManager] Cache update skipped for {email} (not in cache)")

    def delete_pattern(self, pattern: str):
        """Remove all keys matching a pattern (Redis only)."""
        if self.use_redis and hasattr(self.cache, 'client'):
            try:
                cursor = 0
                while True:
                    cursor, keys = self.cache.client.scan(cursor=cursor, match=pattern)
                    if keys:
                        self.cache.client.delete(*keys)
                    if cursor == 0:
                        break
                logger.info(f"[LeadStateManager] Deleted pattern: {pattern}")
            except Exception as e:
                logger.error(f"[LeadStateManager] Pattern delete failed: {e}")
        else:
            # Fallback for InMemory or non-redis: check local cache
            with self._local_lock:
                import fnmatch
                keys_to_del = [k for k in self._local_cache.keys() if fnmatch.fnmatch(k, pattern)]
                for k in keys_to_del:
                    self._local_cache.pop(k, None)
            
            # If it's InMemoryStrategy, we should also check its _data
            from utils.lead_state import InMemoryStrategy
            if isinstance(self.cache, InMemoryStrategy):
                with self.cache._lock:
                    keys_to_del = [k for k in self.cache._data.keys() if fnmatch.fnmatch(k, pattern)]
                    for k in keys_to_del:
                        self.cache._data.pop(k, None)

    def invalidate_lead(self, email: str):
        email = email.strip().lower()
        logger.info(f"[LeadStateManager] FULL Cache INVALIDATED for {email}")
        
        # 1. Invalidate core state
        self.delete(f"lead_state:{email}")
        
        # 2. Invalidate all API caches related to this lead
        # This covers api_cache:lead_info:email, api_cache:lead_overview:email, api_cache:greeting:email, etc.
        self.delete_pattern(f"api_cache:*:{email}*")
        
        # 3. Specifically clear the global summary whenever any lead changes (to keep dashboard fresh)
        self.delete("api_cache:lead_summary")
