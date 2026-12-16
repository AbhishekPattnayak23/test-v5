import time
import logging
import pandas as pd
from functools import wraps
from datetime import datetime
import os
import inspect

logger = logging.getLogger(__name__)

# Global list to collect timing data
_timer_logs = []

def export_timer_logs_to_excel(filename: str = "timer_logs.xlsx"):
    """
    Exports all collected timer logs to an Excel file.
    """
    global _timer_logs
    if not _timer_logs:
        logger.warning("⚠️ No timer logs to export.")
        return

    df = pd.DataFrame(_timer_logs)

    file_path = os.path.abspath(filename)

    # Check if file already exists → append logs
    if os.path.exists(file_path):
        try:
            existing_df = pd.read_excel(file_path)
            df = pd.concat([existing_df, df], ignore_index=True)
        except Exception as e:
            logger.error(f"Failed to read existing Excel file: {e}")

    # Remove exact duplicates across all columns
    df = df.drop_duplicates()

    # Move 'User' and 'Type' to the front if they exist
    cols = df.columns.tolist()
    front_cols = [c for c in ["User", "Type"] if c in cols]
    other_cols = [c for c in cols if c not in front_cols]
    df = df[front_cols + other_cols]

    df.to_excel(file_path, index=False)
    logger.info(f"✅ Timer logs exported to: {file_path}")
    
    # Clear logs to avoid re-appending in the same session
    _timer_logs = []


class timeit:
    """
    Decorator and Context Manager for measuring and logging execution time of a function or code block.
    Also stores logs in Excel for performance tracking.
    
    Args:
        step_name: Custom name for the step.
        user_id_arg: The argument name to look for as User ID (e.g. 'email').
        timing_type: The phase of execution ('Init', 'Run', 'Processing', etc.)
        user_id: Manual override for the user ID.
    """
    def __init__(self, step_name: str = None, timing_type: str = "Run", user_id: str = None):
        self.step_name = step_name
        self.timing_type = timing_type
        self.user_id_override = user_id
        self.user_id = "Unknown"

    def __call__(self, func):
        if inspect.iscoroutinefunction(func):
            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                name = self.step_name or func.__name__
                user_id = self.user_id_override or self._extract_user_id(func, *args, **kwargs)
                
                start_time = time.perf_counter()
                start_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                logger.info(f"[timer]: ⏱️ Starting {self.timing_type} '{name}' for user: {user_id}")

                try:
                    result = await func(*args, **kwargs)
                except Exception as e:
                    logger.error(f"[timer]: ❌ {self.timing_type} '{name}' failed for user {user_id}: {e}")
                    raise e

                end_time = time.perf_counter()
                end_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                duration = end_time - start_time

                logger.info(f"[timer]: ✅ {self.timing_type} '{name}' for user {user_id} completed in {duration:.4f} seconds")

                self._log_entry(user_id, self.timing_type, name, start_timestamp, end_timestamp, duration, func.__name__)

                return result
            return async_wrapper
        else:
            @wraps(func)
            def sync_wrapper(*args, **kwargs):
                name = self.step_name or func.__name__
                user_id = self.user_id_override or self._extract_user_id(func, *args, **kwargs)
                
                start_time = time.perf_counter()
                start_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

                logger.info(f"[timer]: ⏱️ Starting {self.timing_type} '{name}' for user: {user_id}")

                try:
                    result = func(*args, **kwargs)
                except Exception as e:
                    logger.error(f"[timer]: ❌ {self.timing_type} '{name}' failed for user {user_id}: {e}")
                    raise e

                end_time = time.perf_counter()
                end_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                duration = end_time - start_time

                logger.info(f"[timer]: ✅ {self.timing_type} '{name}' for user {user_id} completed in {duration:.4f} seconds")

                self._log_entry(user_id, self.timing_type, name, start_timestamp, end_timestamp, duration, func.__name__)

                return result
            return sync_wrapper

    def __enter__(self):
        self.start_time = time.perf_counter()
        self.start_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.user_id = self.user_id_override or "Unknown"
        logger.info(f"[timer]: ⏱️ Starting context {self.timing_type} '{self.step_name or 'unnamed'}' for user: {self.user_id}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        duration = time.perf_counter() - self.start_time
        end_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        name = self.step_name or "context_block"
        
        if exc_type:
            logger.error(f"[timer]: ❌ context {self.timing_type} '{name}' failed for user {self.user_id}: {exc_val}")
        else:
            logger.info(f"[timer]: ✅ context {self.timing_type} '{name}' for user {self.user_id} completed in {duration:.4f} seconds")
        
        self._log_entry(self.user_id, self.timing_type, name, self.start_timestamp, end_timestamp, duration, "context_manager")
        return False

    def _extract_user_id(self, func, *args, **kwargs):
        user_id = "Unknown"
        
        # 1. Try to find in kwargs (common keys)
        for key in ["email", "lead_email", "recipient_id", "user_id"]:
            if key in kwargs:
                return str(kwargs[key])
        
        # 2. Try to find in args using signature
        try:
            sig = inspect.signature(func)
            bound_args = sig.bind_partial(*args, **kwargs)
            for key in ["email", "lead_email", "recipient_id", "user_id"]:
                if key in bound_args.arguments:
                    return str(bound_args.arguments[key])
        except Exception:
            pass

        # 3. Special case for Pydantic models in args
        if args:
            for arg in args:
                data = None
                if hasattr(arg, "model_dump"): # Pydantic v2
                    data = arg.model_dump()
                elif hasattr(arg, "dict"): # Pydantic v1
                    data = arg.dict()
                
                if data:
                    for key in ["email", "lead_email", "recipient_id", "user_id"]:
                        if key in data:
                            return str(data[key])
        return user_id

    def _log_entry(self, user_id, timing_type, name, start_time, end_time, duration, func_name):
        _timer_logs.append({
            "User": user_id,
            "Type": timing_type,
            "Step Name": name,
            "Start Time": start_time,
            "End Time": end_time,
            "Duration (seconds)": round(duration, 4),
            "Function": func_name
        })
        # export_timer_logs_to_excel("timer_logs.xlsx")
