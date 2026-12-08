import tkinter as tk
from tkinter import (
    scrolledtext,
    messagebox,
    filedialog,
    Listbox,
    ttk,
)
import pygetwindow as gw
import ast
import configparser
import operator
import pyautogui
import threading
import datetime
import queue
import time
import sys
import json
import os
import subprocess
import numpy as np
import keyboard
import cv2
import winsound
import requests
from faker import Faker
from PIL import Image, ImageTk, ImageDraw

import win32gui
import win32con

# import win32api
# --- Constants ---
TRANSPARENCY_COLOR = "#abcdef"
CONTROL_PANEL_BG = "#2E2E2E"
CONTROL_PANEL_FG = "#FFFFFF"
BORDER_COLOR = "#16E4FF"
TITLE_BAR_BG = "#1C1C1C"

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
IMAGE_DIR = os.path.join(SCRIPT_DIR, "images")
HOOK_DIR = os.path.join(SCRIPT_DIR, r"images\pull_result")
AutoHotkeyPath = r"C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe"


# --- Configuration Loading Function (Unchanged) ---
def load_config(filename="config.txt"):
    """Reads key-value pairs from a config file."""
    config = {}
    if not os.path.exists(filename):
        # --- FIX: Create a default config if it doesn't exist to guide the user ---
        try:
            with open(filename, "w") as f:
                f.write("# Paste your Discord webhook URL here\n")
                f.write("Webhook = \n")
                f.write("# Paste your Discord User ID for pings (optional)\n")
                f.write("DiscordID = \n")
        except Exception as e:
            print(f"Could not create default config file: {e}")
        return config  # Return empty if no file
    try:
        with open(filename, "r") as f:
            for line in f:
                if line.strip().startswith("#") or "=" not in line:
                    continue
                key, value = line.strip().split("=", 1)
                config[key.strip()] = value.strip()
    except Exception as e:
        print(f"Error reading config file: {e}")
    return config


_SAFE_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}

_SAFE_UNARY_OPS = {
    ast.Not: operator.not_,
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}


def safe_eval_expr(expression, context):
    """Safely evaluate a scoring rule expression using a strict AST allowlist.

    Permits only literals, context variable lookups, container literals/subscripts,
    boolean/ternary logic, comparisons, and basic arithmetic. Rejects attribute
    access (e.g., ``__class__``), function/method calls, and all other AST nodes.
    """
    tree = ast.parse(expression, mode="eval")

    def _eval(node):
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float, str, bool)) or node.value is None:
                return node.value
            raise ValueError(f"Disallowed constant type: {type(node.value).__name__}")
        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load) or node.id.startswith("__"):
                raise ValueError(f"Disallowed variable name: {node.id}")
            if node.id not in context:
                raise ValueError(f"Unknown variable in rule expression: {node.id}")
            return context[node.id]
        if isinstance(node, ast.List):
            return [_eval(elt) for elt in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(_eval(elt) for elt in node.elts)
        if isinstance(node, ast.Dict):
            if any(k is None for k in node.keys):
                raise ValueError("Dict unpacking is not allowed in rule expressions")
            return {_eval(k): _eval(v) for k, v in zip(node.keys, node.values)}
        if isinstance(node, ast.Subscript):
            container = _eval(node.value)
            if not isinstance(container, (dict, list, tuple, str)):
                raise ValueError(f"Subscript not allowed on {type(container).__name__}")
            key = _eval(node.slice)
            return container[key]
        if isinstance(node, ast.BinOp):
            op_fn = _SAFE_BIN_OPS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"Disallowed binary operator: {type(node.op).__name__}")
            return op_fn(_eval(node.left), _eval(node.right))
        if isinstance(node, ast.UnaryOp):
            op_fn = _SAFE_UNARY_OPS.get(type(node.op))
            if op_fn is None:
                raise ValueError(f"Disallowed unary operator: {type(node.op).__name__}")
            return op_fn(_eval(node.operand))
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result = True
                for val in node.values:
                    result = _eval(val)
                    if not result:
                        return result
                return result
            if isinstance(node.op, ast.Or):
                result = False
                for val in node.values:
                    result = _eval(val)
                    if result:
                        return result
                return result
            raise ValueError(f"Disallowed boolean operator: {type(node.op).__name__}")
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op, comparator in zip(node.ops, node.comparators):
                op_fn = _SAFE_CMP_OPS.get(type(op))
                if op_fn is None:
                    raise ValueError(f"Disallowed comparison operator: {type(op).__name__}")
                right = _eval(comparator)
                if not op_fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return _eval(node.body) if _eval(node.test) else _eval(node.orelse)
        raise ValueError(f"Disallowed AST node in rule expression: {type(node).__name__}")

    return _eval(tree)


class LiveDetectionLogger(threading.Thread):
    """
    A unified, non-blocking logger that writes various types of messages to a file
    on a separate thread, preserving detailed information.
    """

    def __init__(self, log_dir="logs"):
        super().__init__()
        self.message_queue = queue.Queue()
        self.running = True
        self.log_file = None
        self.log_dir = os.path.join(
            SCRIPT_DIR, log_dir
        )  # Use SCRIPT_DIR for consistency

        if not os.path.exists(self.log_dir):
            os.makedirs(self.log_dir)

        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        self.filepath = os.path.join(
            self.log_dir, f"full_automation_log_{timestamp}.txt"
        )

        # Open file in append mode. Use 'w' for fresh log each time if preferred.
        self.log_file = open(self.filepath, "w", encoding="utf-8")

        # Define headers for different log types
        self.headers = {
            "GENERAL": f"{'Timestamp':<12} | {'Level':<10} | {'Component':<15} | {'Message'}\n",
            "DETECTION": (
                f"{'Timestamp':<12} | {'Component':<15} | {'Image Searched':<35} | "
                f"{'Confidence':>12} | {'Threshold':>11} | {'Result':<8} | {'Purpose'}\n"
            ),
        }

        self._write_header("GENERAL")
        self.log_file.flush()  # Ensure header is written immediately

    def _write_header(self, header_type):
        """Helper to write specific log headers."""
        if header_type in self.headers:
            self.log_file.write("\n" + "=" * 120 + "\n")
            self.log_file.write(self.headers[header_type])
            self.log_file.write("=" * 120 + "\n")

    def run(self):
        """The main loop for the logging thread. Reads from queue and writes to file."""
        while self.running or not self.message_queue.empty():
            try:
                log_data = self.message_queue.get(timeout=0.1)

                if log_data is None:  # Sentinel value to stop
                    self.running = False
                    continue

                log_type = log_data["type"]
                message = log_data["message"]

                if log_type == "GENERAL":
                    self.log_file.write(message + "\n")
                elif log_type == "DETECTION":
                    # For detailed detection logs, ensure a header is written if it's the first.
                    if not hasattr(self, "_detection_header_written"):
                        self._write_header("DETECTION")
                        self._detection_header_written = True
                    self.log_file.write(message + "\n")

                self.log_file.flush()
                self.message_queue.task_done()
            except queue.Empty:
                if not self.running:
                    break
                time.sleep(0.01)  # Small sleep if queue is empty
            except Exception as e:
                print(f"Error in LiveDetectionLogger: {e}")

    def log_general(self, message):
        """Logs a general message (e.g., info, warning, error)."""
        timestamp = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
        formatted_message = (
            f"{timestamp:<12} | {'GENERAL':<10} | {'MAIN':<15} | {message}"
        )
        self.message_queue.put({"type": "GENERAL", "message": formatted_message})

    def log_detection(self, purpose, image_key, result_dict):
        """Logs detailed image detection results."""
        timestamp = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
        confidence = result_dict["confidence"]
        threshold = result_dict["threshold"]
        is_match = confidence >= threshold
        result_str = "FOUND" if is_match else "Miss"

        formatted_message = (
            f"{timestamp:<12} | {purpose:<15} | {image_key:<35} | "
            f"{confidence * 100:>11.2f}% | {threshold * 100:>10.2f}% | {result_str:<8}"
        )
        self.message_queue.put({"type": "DETECTION", "message": formatted_message})

    def stop(self):
        """Signals the logging thread to stop and waits for it to finish."""
        self.running = False
        self.message_queue.put(None)  
        self.join(timeout=5)

        if self.is_alive():
            print("Warning: LiveDetectionLogger did not terminate gracefully.")
        if self.log_file:
            self.log_file.write("\n" + "=" * 120 + "\n")
            self.log_file.write("Automation log file closed.\n")
            self.log_file.close()
            self.log_file = None


class MacroWorker(threading.Thread):
    def __init__(
        self,
        log_queue,
        debug_queue,
        game_region,
        targets_config,
        webhook_url,
        discord_id,
        ahk_path,
        game_window_title,
        config,
        app_instance
    ):
        super().__init__()
        # --- Standard setup ---
        self.log_queue = log_queue
        self.debug_queue = debug_queue
        self.game_region = game_region
        self.targets_config = targets_config
        self.webhook_url = webhook_url
        self.discord_id = discord_id
        self.ahk_path = ahk_path
        self.config = config
        self.app_instance = app_instance
        self.game_window_title = game_window_title
        self.running = True
        self.paused = False
        self.pause_event = threading.Event()
        self.pause_event.set()
        self.ahk_proc = None
        self.command_file_path = os.path.join(SCRIPT_DIR, "command.txt")
        self.rules = self.load_rules()
        self.faker = Faker()
        self.last_pull_results_box = None

      
        self.current_state = "LOGIN"
        self.priority_overrides = {}

        self.cooldown_until = 0
        self.reroll_count = 1
        self.left_arrow_clicks = 0
        self.delete_clicks = 0
        self.is_successful_account = False
        self.detection_logger = LiveDetectionLogger()
        self.pull_count_current_reroll = 0 
        self.cumulative_score = 0.0
        try:
            # Read stopping threshold from config.txt
            self.total_score_threshold = float(self.config.get("TotalScoreThreshold", "10.0"))
            # Read notification threshold from config.txt
            self.notification_threshold = float(self.config.get("NotificationThreshold", "0.0"))
        except ValueError:
            self.log("WARNING: Invalid 'TotalScoreThreshold' or 'NotificationThreshold' in config.txt. Using defaults.")
            self.total_score_threshold = 10.0
            self.notification_threshold = 0.0 


        self.action_handlers = {
            "tap_to_start": {
                "action": self.action_run_sequence,
                "states": ["LOGIN"],
                "priority": 20,
                "next_state": "USER_DATA_REGION",
                "confidence": 0.5,
                "sequence": [
                    {
                        "action": "perform_action",
                        "timeout": 5,
                        "delay_before": 0.5,
                        "on_find": [
                            {
                                "image": "tap_to_start",
                                "do": ["click",{"run_hook": "hook_align_game_window"}],
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Click TOS 'View' button and handle browser",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "tos",
                                "find_target": "view_button.png",
                                "do": "handle_browser",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Click Privacy 'View' button and handle browser",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "privacy",
                                "find_target": "view_button.png",
                                "do": "handle_browser",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Click the final 'I Agree' button",
                        "timeout": 5,
                        "on_find": [
                            {
                                "image": "I_agree_button.png",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                ],
            },
            "change_region_button.png": {
                "action": self.action_run_sequence,
                "states": ["USER_DATA_REGION"],
                "priority": 10,
                "next_state": "USER_DATA_BIRTHDATE",
                "sequence": [
                    {
                        "action": "perform_action",
                        "timeout": 5,
                        "on_find": [
                            {
                                "image": "change_region_button.png",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Click OK button (first time)",
                        "timeout": 5,
                        "on_find": [
                            {
                                "image": "ok_button",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Click OK button (second time)",
                        "timeout": 5,
                        "on_find": [
                            {
                                "image": "ok_button",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                ],
            },
            "birthdate_input_field.png": {
                "action": self.action_run_sequence,
                "states": ["USER_DATA_BIRTHDATE"],
                "priority": 10,
                "next_state": "USER_SKIP",
                "sequence": [
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "birthdate_input_field.png",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "type_text",
                        "text": self.config.get("Birthdate", "199001"),
                    },
                    {
                        "action": "perform_action",
                        "description": "Click OK after typing birthdate",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "ok_button",
                                "do": "click",
                                "then": "end_step_success",
                            },
                        ],
                    },
                ],
            },
            "skip_button.png": {
                "action": self.action_run_sequence,
                "sequence": [
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "skip_button.png",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                ],
                "states": ["USER_SKIP"],
                "next_state": "USER_DATA_NAME",
            },
            "name_input_field.png": {
                "action": self.action_run_sequence,
                "states": ["USER_DATA_NAME"],
                "priority": 10,
                "next_state": "FAST_FORWARD",
                "sequence": [
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "name_input_field.png",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "type_text",
                        "text": self.config.get("PlayerName", "{random}"),
                    },
                    {
                        "action": "perform_action",
                        "description": "Click Register after typing name",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "register_button.png",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 15,
                        "on_find": [
                            {
                                "image": "ok_button",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                ],
            },
            "fast_forward": {
                "action": self.action_run_sequence,
                "states": ["FAST_FORWARD"],
                "priority": 10,
                "next_state": "GIFTS",
                "sequence": [
                    {
                        "action": "perform_action",
                        "description": "Handle fast-forwarding cutscenes",
                        "timeout": 60,
                        "on_find": [
                            {
                                "image": "close_button.png",
                                "do": "click",
                                "then": "end_step_success",
                            },
                            {
                                "image": "fast_forward",
                                "do": {"mash": {"times": 35, "delay": 0.22}},
                                "then": "end_step_success",
                            },
                        ],
                    }
                ],
            },
            "have_gifts": {
                "action": self.action_run_sequence,
                "states": ["GIFTS"],
                "priority": 10,
                "next_state": "SUMMONING",
                "sequence": [
                    {
                        "action": "perform_action",
                        "description": "Handle the entire gift collection process",
                        "timeout": 3,
                        "on_timeout" : "succeed",
                        "on_find": [
                            {
                                "image": "close_button",
                                "do": "click",
                                "then": "restart_step",
                                "confidence": 0.7,
                                "priority": 11,
                                "optional": True
                            },
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Handle the entire gift collection process",
                        "timeout": 7,
                        "on_find": [
                            {
                                "image": "have_gifts",
                                "do": "click",
                                "then": "end_step_success",
                                "confidence": 0.4,
                                "optional": True
                            },
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "collect_all_button.png",
                                "do": "click",
                                "then": "end_step_success",
                                "confidence": 0.7,
                                "optional": True
                            },
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Handle the entire gift collection process",
                        "timeout": 7.2,
                        "on_timeout" : "succeed",
                        "on_find": [  {"image": "close_button", "do": "click", "then": "restart_step"},]
                        },
                    {
                        "action": "perform_action",
                        "description": "Navigate to the correct summon banner",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "scout.png",
                                "do": "click",
                                "then": "end_step_success",
                            },
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Click scout again (first time)",
                        "timeout": 10,
                        "delay_before": 0.5,
                        "on_find": [
                            {
                                # "exclude_if_near": ["pls_no_banner.png"], 
                                "image": "love_banner.png",
                                "do": ["click",{"run_hook": "hook_align_game_window"}],
                                "then": "end_step_success",
                                "confidence": 0.29,
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Click the banner button",
                        "timeout": 5,
                        "on_find": [
                            {
                                "image": "specific_banner",
                                "do": "click",
                                "then": "end_step_success",
                                "confidence": 0.29,
                            },
                        ],
                    },
                    {
                        "action": "perform_action",
                        "description": "Click scout again (first time)",
                        "timeout": 5,
                        "on_find": [
                            {
                                "image": "scout_banner",
                                "do": "click",
                                "then": "end_step_success",
                                "confidence": 0.4,
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "scout_button.png",
                                "do": "click",
                                "then": "end_step_success",
                                "confidence": 0.7,
                            },
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 7,
                        "on_timeout" : "succeed",
                        "on_find": [
                            {
                                "image": "fast_forward",
                                "do": "click",
                                "then": "restart_step",
                                "confidence": 0.7,

                            },
                        ],
                    },
                ],  
            },

            "scout_again_button.png": {
                "action": self.action_run_sequence,
                "states": ["SUMMONING"],
                "next_state": "RESETTING",
                "sequence": [
                {
                    "action": "perform_action",
                    "timeout": 240,
                    "on_timeout": "succeed",
                    "on_find": [

                        {
                            "image": "fast_forward",
                            "confidence": 0.6,
                            "do": "click",
                            "then": "restart_step",
                            "priority": 8
                        },
                        {
                            "image": "scout_again_button.png",
                            "confidence": 0.6,
                            "delay_before": 0.2,
                            "delay_after": 1.5,
                            "do": [
                                {"run_hook": "hook_check_pull_results"},
                                "click",
                            ],
                            "then": "restart_step",
                             "priority": 9
                        },
                        {
                            "image": "scout_button.png",
                            "confidence": 0.6,
                            "do": "click",
                            "then": "restart_step",
                            "priority": 10
                        },
                        {

                            "image": "purchase_full.png", 
                            "do": "none",
                            "then": "end_step_success", 
                            "confidence": 0.9,
                            "priority": 12,
                            "optional": True
                        }
                    ],
                    }
                 ]
            },

            "cancel_button.png": {
                "action": self.action_run_sequence,
                "states": ["RESETTING"],
                "next_state": "LOGIN",
                "priority": 10,
                "sequence": [
                    {
                        "action": "perform_action",
                        "timeout": 5,
                        "on_find": [
                            {
                                "image": "cancel_button.png",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 5,
                        "delay_before": 0.5,
                        "on_find": [
                            {
                                "image": "to_title_screen_button.png",
                                "do": ["click",{"run_hook": "hook_align_game_window"},
                                       {"run_hook": "hook_reset_reroll"}
                                       ],
                                "then": "end_step_success",
                                "confidence": 0.5,
                            }
                        ],
                    },
                      {
                        "action": "perform_action",
                        "timeout": 10,
                        "optional": True,
                        "on_find": [
                            {
                                "image": "black_screen.png",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "optional": True,
                        "on_find": [
                            {
                                "image": "first.png",
                                "do": "click",
                                "confidence": 0.5,
                                "then": "end_step_success",
                            }
                        ],
                    },
                 
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "three_lines_button.png",
                                "do": "click",
                                "then": "end_step_success",
                                "confidence": 0.4
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "on_find": [
                            {
                                "image": "reset_user_data_button.png",
                                "confidence": 0.5,
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 3,
                        "on_timeout" : "succeed",
                        "on_find": [
                            {
                                "image": "delete_user_data_button.png",
                                "do": "click",
                                "confidence": 0.79,
                                "then": "restart_step",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "delay_before": 0.5,
                        "on_find": [
                            {
                                "image": "close_button",
                                "do": ["click",{"run_hook": "hook_align_game_window"}],
                                "confidence": 0.5,
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "optional": True,
                        "on_find": [
                            {
                                "image": "black_screen.png",
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                    {
                        "action": "perform_action",
                        "timeout": 10,
                        "optional": True,
                        "on_find": [
                            {
                                "image": "first.png",
                                "confidence": 0.5,
                                "do": "click",
                                "then": "end_step_success",
                            }
                        ],
                    },
                 
                ],
            },
        }

    def load_rules(self):
        """
        Loads and parses the hybrid scoring rules from rules.txt.
        It separates rules into 'per_card' and 'global' categories.
        """
        rules_path = os.path.join(SCRIPT_DIR, "rules.txt")
        if not os.path.exists(rules_path):
            self.log("WARNING: rules.txt not found. No scoring rules loaded.")
            return {}

        parser = configparser.ConfigParser()
        try:
            parser.read(rules_path)
            rules = {
                "per_card": dict(parser.items("Per_Card_Scoring"))
                if parser.has_section("Per_Card_Scoring")
                else {},
                "global": dict(parser.items("Global_Scoring"))
                if parser.has_section("Global_Scoring")
                else {},
            }
            per_card_count = len(rules["per_card"])
            global_count = len(rules["global"])
            self.log(
                f"Loaded {per_card_count} per-card and {global_count} global scoring rules."
            )
            return rules
        except Exception as e:
            self.log(
                f"ERROR: Could not parse rules.txt. Check for [Per_Card_Scoring] and [Global_Scoring] sections. Details: {e}"
            )
            return {}

    def _boxes_are_near(self, box_a, box_b, padding=30):
            """
            Checks if two bounding boxes are near each other by inflating box_a
            and checking for intersection with box_b.
            Boxes are in (left, top, width, height) format.
            """
            # Inflate box_a by the padding amount
            ax, ay, aw, ah = box_a
            inflated_ax1, inflated_ay1 = ax - padding, ay - padding
            inflated_ax2, inflated_ay2 = ax + aw + padding, ay + ah + padding

            # Get the corners of box_b
            bx, by, bw, bh = box_b
            bx1, by1 = bx, by
            bx2, by2 = bx + bw, by + bh

            # Check for intersection between inflated box_a and box_b
            # If they do not overlap, one of these will be true
            if inflated_ax2 < bx1 or inflated_ax1 > bx2 or inflated_ay2 < by1 or inflated_ay1 > by2:
                return False
            
            # If they do not not-overlap, they must overlap.
            return True

    def set_cooldown(self, seconds):
        """Prevents the bot from taking new actions for a set duration."""
        self.cooldown_until = time.time() + seconds
        self.log(f"System cooldown initiated for {seconds} seconds.")

    def stop(self):
        """Signals the thread to terminate its loop and exit cleanly."""
        self.running = False

    def ahk_command(self, command_string):
        """Writes a command to a file for the AHK script to read."""
        if not (self.ahk_proc and self.ahk_proc.poll() is None):
            self.log("Error: AHK helper script is not running.")
            return False  # Return failure
        try:
            with open(self.command_file_path, "w") as f:
                f.write(command_string)
            time.sleep(0.1)
            return True  # Return success
        except Exception as e:
            self.log(f"Error writing AHK command file: {e}")
            return False

    def log(self, message):
        if hasattr(self, "detection_logger") and self.detection_logger:
            self.detection_logger.log_general(message)
        if self.running:
            self.log_queue.put(
                f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {message}"
            )

    def pause(self):
        self.pause_event.clear()
        self.paused = True
        self.log("Macro paused.")

    def resume(self):
        self.pause_event.set()
        self.paused = False
        self.log("Macro resumed.")

    def _rename_files(self, folder_path):
        """
        Checks files in a given folder. If they are not named in the
        'foldername_XX.png' format, it renames them automatically.
        """
        try:
            folder_name = os.path.basename(folder_path)
            files_to_process = [
                f
                for f in os.listdir(folder_path)
                if f.endswith((".png", ".jpg", ".jpeg"))
            ]

            # --- CORRECTED LOGIC ---
            # A file needs renaming if it does not start with the folder's name followed by an underscore.
            needs_rename = any(
                not os.path.splitext(f)[0].startswith(f"{folder_name}_")
                for f in files_to_process
            )

            if not needs_rename:
                return  # All files are already correctly named.

            self.log(f"Auto-renaming images in '{folder_name}' folder...")

            temp_folder_path = os.path.join(folder_path, "_temp_rename")
            if not os.path.exists(temp_folder_path):
                os.makedirs(temp_folder_path)

            for filename in files_to_process:
                # Use a try-except block here in case a file is locked
                try:
                    os.rename(
                        os.path.join(folder_path, filename),
                        os.path.join(temp_folder_path, filename),
                    )
                except OSError:
                    pass  # Ignore files that can't be moved

            temp_files = sorted(
                [f for f in os.listdir(temp_folder_path)],
                key=lambda f: os.path.getmtime(os.path.join(temp_folder_path, f)),
            )

            renamed_count = 0
            for i, temp_filename in enumerate(temp_files):
                file_extension = os.path.splitext(temp_filename)[1]

                # --- CORRECTED FILENAME FORMAT ---
                # New filename will be like: C:\path\to\images\skip_button\skip_button_01.png
                new_filename = f"{folder_name}_{i + 1:02d}{file_extension}"

                os.rename(
                    os.path.join(temp_folder_path, temp_filename),
                    os.path.join(folder_path, new_filename),
                )
                renamed_count += 1

            os.rmdir(temp_folder_path)
            self.log(f"Successfully auto-renamed {renamed_count} images.")

        except Exception as e:
            self.log(f"ERROR during auto-renaming: {e}")
            # Clean up temp folder on error if it exists
            if "temp_folder_path" in locals() and os.path.exists(temp_folder_path):
                import shutil

                shutil.rmtree(temp_folder_path, ignore_errors=True)

    def _calculate_iou(self, boxA, boxB):
        """
        Calculates the Intersection over Union (IoU) of two bounding boxes.
        Boxes are expected in (x, y, w, h) format.
        """
        # Determine the coordinates of the intersection rectangle
        xA = max(boxA[0], boxB[0])
        yA = max(boxA[1], boxB[1])
        xB = min(boxA[0] + boxA[2], boxB[0] + boxB[2])
        yB = min(boxA[1] + boxA[3], boxB[1] + boxB[3])

        # Compute the area of intersection rectangle
        interArea = max(0, xB - xA + 1) * max(0, yB - yA + 1)

        # Compute the area of both the prediction and ground-truth rectangles
        boxAArea = boxA[2] * boxA[3]
        boxBArea = boxB[2] * boxB[3]

        iou = interArea / float(boxAArea + boxBArea - interArea)

        # Return the IoU
        return iou


    def evaluate_pull_results(self, screenshot_path):
        """
        Captures a fresh screenshot of the current pull results,
        Performs scoring, updates cumulative counts and the cumulative score,
        highlights found targets, and sends notifications if the pull is noteworthy
        or the cumulative score goal is met.
        Calls self.stop() if the cumulative score goal is met.
        Returns True if the pull itself contained any targets and its score was noteworthy,
        False otherwise.
        """
        self.pause_event.wait()
        if not self.running:
            return False

        if not screenshot_path or not os.path.exists(screenshot_path):
            self.log(f"ERROR: evaluate_pull_results called without a valid screenshot path: {screenshot_path}")
            return False

        haystack_image_pil = None
        haystack_cv = None
        try:
            haystack_image_pil = Image.open(screenshot_path)
            # CONVERT PIL Image to OpenCV (NumPy array) format (BGR color order)
            haystack_cv = cv2.cvtColor(np.array(haystack_image_pil), cv2.COLOR_RGB2BGR)
            self.log(f"...Loaded screenshot from disk for evaluation: {screenshot_path}")
        except Exception as e:
            self.log(f"ERROR: Could not open provided screenshot for evaluation '{screenshot_path}': {e}")
            return False

        found_cards_in_this_pull = {} 
        target_found_any_in_this_pull = False


        iou_threshold = 0.3

        for filename, config in self.targets_config.items():
            target_template_filepath = config.get("filepath")
            if not target_template_filepath or not os.path.exists(target_template_filepath):
                self.log(f"WARNING: Target template '{filename}' not found at '{target_template_filepath}'. Skipping.")
                continue

            try:
                card_search_confidence = config.get("confidence", 0.7)

                needle_img_raw = cv2.imread(target_template_filepath, cv2.IMREAD_UNCHANGED)
                if needle_img_raw is None:
                    self.log(f"WARNING: Could not load target template image '{target_template_filepath}'. Skipping.")
                    continue

                needle_image_cv = cv2.cvtColor(needle_img_raw, cv2.COLOR_BGRA2BGR) if needle_img_raw.shape[2] == 4 else needle_img_raw

                needle_h, needle_w = needle_image_cv.shape[:2]

                if needle_h > haystack_cv.shape[0] or needle_w > haystack_cv.shape[1]:
                    self.log(f"WARNING: Template '{filename}' ({needle_w}x{needle_h}) is larger than the screenshot region ({haystack_cv.shape[1]}x{haystack_cv.shape[0]}). Skipping.")
                    continue

                result = cv2.matchTemplate(haystack_cv, needle_image_cv, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, _ = cv2.minMaxLoc(result)
                    
          
                y_coords, x_coords = np.where(result >= card_search_confidence)

                if len(y_coords) == 0:
                    self.log(f"  [-] No match for '{filename}'. Highest confidence: {max_val:.3f} (Threshold: {card_search_confidence:.3f})")
                    continue

                candidate_boxes = []
                candidate_confidences = []
                for (x, y) in zip(x_coords, y_coords):
                    candidate_boxes.append((x, y, needle_w, needle_h))
                    candidate_confidences.append(result[y, x])

                if len(candidate_boxes) > 0:
                    candidate_boxes = np.array(candidate_boxes)
                    candidate_confidences = np.array(candidate_confidences)
                    indices = np.argsort(candidate_confidences)[::-1]
                    selected_boxes = []
                    iou_threshold = 0.3  
                    
                    while len(indices) > 0:
                        i = indices[0]
                        selected_boxes.append(candidate_boxes[i])
                        indices = indices[1:]
                        if len(indices) == 0:
                            break
                        # NMS calculation
                        keep_mask = [self._calculate_iou(selected_boxes[-1], box) < iou_threshold for box in candidate_boxes[indices]]
                        indices = indices[np.array(keep_mask)]

                    if len(selected_boxes) > 0:
                        self.log(f"  [+] Found {len(selected_boxes)} unique instance(s) of target '{filename}' after NMS.")
                        found_cards_in_this_pull[filename] = {
                            "count": len(selected_boxes),
                            "boxes": selected_boxes, 
                        }
                        target_found_any_in_this_pull = True

            except Exception as e:
                self.log(f"An unexpected error occurred while searching for target '{filename}': {e}")


        if not target_found_any_in_this_pull:
            self.log("No configured target cards found in this pull screenshot.")
        self.log("--- Calculating Score and Updating Cumulative Target Counts ---")
        per_card_score = 0
        tier_counts_this_pull = {"SS": 0, "S": 0, "A": 0, "B": 0}
        total_card_count_this_pull = 0

        for filename, data_this_pull in found_cards_in_this_pull.items():
            if filename in self.targets_config:
                self.targets_config[filename]["found"] += data_this_pull["count"]
                self.log(f"  [+] '{filename}': Found {data_this_pull['count']} in this pull. Cumulative total: {self.targets_config[filename]['found']}/{self.targets_config[filename]['goal_count']}")

              
                card_tier = self.targets_config[filename].get("tier", "B")
                card_context = {"tier": card_tier, "count": data_this_pull["count"]}
                card_total_score = 0
                for rule_name, expression in self.rules.get("per_card", {}).items():
                    try:
                        score_from_rule = safe_eval_expr(expression, card_context)
                        if score_from_rule > 0:
                            self.log(f"  [+] Card '{filename}' (Tier: {card_tier}, Count: {data_this_pull['count']}) rule '{rule_name}' contributed: {score_from_rule:.2f} points.")
                        card_total_score += score_from_rule
                    except Exception as e:
                        self.log(f"  [!] Error in per-card rule '{rule_name}' for '{filename}': {e}")
                per_card_score += card_total_score

             
                tier_counts_this_pull[card_tier] += data_this_pull["count"]
                total_card_count_this_pull += data_this_pull["count"]

        self.log(f"--- Subtotal from Per-Card rules for this pull: {per_card_score:.2f} ---")

      
        global_context_this_pull = tier_counts_this_pull.copy()
        global_context_this_pull["total_cards"] = total_card_count_this_pull
        global_context_this_pull["per_card_score"] = per_card_score

        global_bonus_score = 0
        self.log("--- Calculating Global Scores for This Pull ---")
        for rule_name, expression in self.rules.get("global", {}).items():
            try:
                partial_score = safe_eval_expr(expression, global_context_this_pull)
                if partial_score > 0:
                    self.log(f"  [+] Global rule '{rule_name}' contributed: {partial_score:.2f} points to this pull's score.")
                global_bonus_score += partial_score
            except Exception as e:
                self.log(f"  [!] Error in global rule '{rule_name}': {e}")

        final_score_this_pull = per_card_score + global_bonus_score
        self.log(f"--- FINAL SCORE for this pull: {final_score_this_pull:.2f} ---")


        self.cumulative_score += final_score_this_pull
        self.log(f"--- CUMULATIVE SCORE updated: {self.cumulative_score:.2f} (Threshold: {self.total_score_threshold:.2f}) ---")

        is_pull_noteworthy_for_notification = (final_score_this_pull >= self.notification_threshold)
        cumulative_score_goal_met = (self.cumulative_score >= self.total_score_threshold)

        notification_image_path = None
        if is_pull_noteworthy_for_notification or cumulative_score_goal_met:
            self.log("...Highlighting found targets on screenshot for notification...")
            try:
                draw = ImageDraw.Draw(haystack_image_pil)

                for filename, data_this_pull in found_cards_in_this_pull.items():
                    for box in data_this_pull["boxes"]:
                        if len(box) == 4:
                            left, top, width, height = box
                            p1 = (left, top)
                            p2 = (left + width, top + height)
                            draw.rectangle([p1, p2], outline="lime", width=4)
                        else:
                            self.log(f"WARNING: Invalid box format for drawing: {box}")

                timestamp_highlighted = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_highlighted")
                highlighted_path_to_save = os.path.join(
                    HOOK_DIR, f"highlighted_pull_{timestamp_highlighted}.png"
                )
                haystack_image_pil.save(highlighted_path_to_save)
                notification_image_path = highlighted_path_to_save
                self.log(f"...Successfully created highlighted image: {notification_image_path}")

            except Exception as e:
                self.log(f"ERROR: Could not draw highlights on screenshot: {e}. Sending original raw screenshot.")
                notification_image_path = screenshot_path 

            hits_for_webhook = []
            for filename, data_this_pull in found_cards_in_this_pull.items():
                if filename in self.targets_config: 
                    hits_for_webhook.append({
                        "name": filename,
                        "found_now": data_this_pull["count"], 
                        "cumulative_found": self.targets_config[filename]["found"],
                        "goal_count": self.targets_config[filename]["goal_count"], 
                        "tier": self.targets_config[filename].get("tier", "B")
                    })


            self.send_webhook_notification(
                hits_for_webhook,
                notification_image_path,
                original_raw_screenshot_path=screenshot_path, 
                cumulative_score_goal_met=cumulative_score_goal_met, 
                current_cumulative_score=self.cumulative_score, 
                current_reroll_count=self.reroll_count,
                current_pull_count=self.pull_count_current_reroll 
            )
        else:
             if os.path.exists(screenshot_path):
                 try:
                     os.remove(screenshot_path)
                     self.log(f"...Deleted raw screenshot for non-noteworthy pull: {screenshot_path}")
                 except Exception as e:
                     self.log(f"WARNING: Could not delete raw screenshot '{screenshot_path}': {e}")


        if cumulative_score_goal_met:
            self.log("CUMULATIVE SCORE GOAL MET! Stopping macro. Account is ready.")
            self.is_successful_account = True 
            self.stop() 
            return True 


        self.log("Cumulative score goal not yet met. Continuing pulls.")
        self.is_successful_account = False 


        return is_pull_noteworthy_for_notification


    def send_webhook_notification(self, hits, image_path, original_raw_screenshot_path=None, cumulative_score_goal_met=False, current_cumulative_score=0.0, current_reroll_count=0, current_pull_count=0): # NEW args in signature
        """
        Sends a Discord webhook notification with the highlighted image and cumulative progress.
        Attempts to delete the original_raw_screenshot_path after sending.
        """
        if not self.webhook_url:
            self.log("WARNING: Webhook URL is not configured. Skipping Discord notification.")
            return

        self.log("Sending Discord notification with screenshot...")
        ping_message = (
            f"<@{self.discord_id}>"
            if self.discord_id and self.discord_id.isdigit()
            else ""
        )

        title_prefix = "🥳 Reroll Success!" if cumulative_score_goal_met else "🎯 Noteworthy Pull!"
        found_names_current_pull = ", ".join([f"`{hit['name']}` x{hit['found_now']}" for hit in hits])
        
        # MODIFIED: Include reroll and pull count in title
        title = f"Reroll #{current_reroll_count} | Pull #{current_pull_count} | {title_prefix} {found_names_current_pull}" if found_names_current_pull else f"Reroll #{current_reroll_count} | Pull #{current_pull_count} | {title_prefix} (No new targets in this pull)"

        description = "A noteworthy pull occurred with new targets found."
        if cumulative_score_goal_met:
            description = "Congratulations! The overall score goal for the account has been met."

        color = 3066993 # Green for success/noteworthy

        fields = []
        for hit in hits:
            # Show "goal" for context, but emphasize "cumulative_found" for progress
            fields.append({
                "name": f"{hit['name']} (Tier: {hit['tier']})",
                "value": f"Found in this pull: **{hit['found_now']}**\nCumulative: **{hit['cumulative_found']}** (Goal: {hit['goal_count']})",
                "inline": False,
            })

        # Add a field for overall score progress
        fields.append({
            "name": "Overall Account Score:",
            "value": f"Current: **{current_cumulative_score:.2f}** / Goal: **{self.total_score_threshold:.2f}**",
            "inline": False
        })

        payload_json = {
            "content": ping_message,
            "embeds": [
                {
                    "title": title,
                    "description": description,
                    "color": color,
                    "fields": fields,
                    "image": {"url": f"attachment://{os.path.basename(image_path)}"},
                }
            ],
        }

        try:
            with open(image_path, "rb") as f:
                files = {
                    "file": (os.path.basename(image_path), f, "image/png")
                }
                resp = requests.post(
                    self.webhook_url,
                    files=files,
                    data={"payload_json": json.dumps(payload_json)}
                )
            resp.raise_for_status()
            self.log("Discord notification sent successfully.")

            # Attempt to delete the original raw screenshot AFTER successful notification
            if original_raw_screenshot_path and os.path.exists(original_raw_screenshot_path):
                try:
                    os.remove(original_raw_screenshot_path)
                    self.log(f"...Deleted original raw screenshot: {original_raw_screenshot_path}")
                except Exception as e:
                    self.log(f"WARNING: Could not delete original raw screenshot '{original_raw_screenshot_path}': {e}")

        except requests.exceptions.RequestException as e:
            self.log(f"ERROR sending webhook: {e}")
            if hasattr(e, 'response') and e.response is not None:
                self.log(f"Webhook response content: {e.response.text}")
        except Exception as e:
            self.log(f"An unexpected error occurred during webhook sending: {e}")

    def run(self):
        """
        The main control loop for the macro worker thread.
        This loop orchestrates the bot's state and actions.
        """
        self.detection_logger.start()
        ahk_script_path = os.path.join(SCRIPT_DIR, "macro_helper.ahk")
        try:
            if os.path.exists(self.command_file_path):
                os.remove(self.command_file_path)
            self.ahk_proc = subprocess.Popen(
                [self.ahk_path, ahk_script_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            self.log("AutoHotkey helper script launched.")
        except Exception as e:
            self.log(f"FATAL AHK Error: {e}")
            return


        try:
            while self.running:
                self.pause_event.wait()

                if time.time() < self.cooldown_until:
                    time.sleep(0.25)
                    continue

                # The screenshot is taken here, and then directly used by run_action_pass
                screenshot = pyautogui.screenshot(region=self.game_region)
                
                # The focus lock and global interrupt logic (the large 'if self.focus_anchor is not None:' block)
                # has been removed. The flow now directly proceeds to the primary action evaluation.
                
                if self.run_action_pass(screenshot, self.current_state):
                    continue

                self.log("No recognized actions found. Waiting...")
                time.sleep(1.0) # Changed this back to 1.0s wait as per common practice if no action is found

        finally:
            if self.detection_logger:
                self.log("Stopping logger thread...")
                self.detection_logger.stop()
                self.log("logger thread terminated.")
            if self.ahk_proc:
                self.log("Terminating AHK helper...")
                self.ahk_command("exit")
                self.ahk_proc.terminate()
                self.ahk_proc.wait(timeout=2)
                self.log("AHK helper terminated.")

            if self.is_successful_account:
                self.log("Playing success notification sound...")
                try:
                    winsound.Beep(1000, 1000)
                    time.sleep(0.2)
                    winsound.Beep(1200, 1000)
                except Exception as e:
                    self.log(f"WARNING: Could not play success sound: {e}")

        self.log("All worker threads terminated.")

    def action_run_sequence(self, image_key, match_info, data):
        """A dedicated action to directly trigger a managed sequence."""
        self.log(f"--- Triggering sequence from handler '{image_key}' ---")
        self.hook_run_sequence(data)
        return True


    def run_action_pass(self, screenshot, state_to_check, target_list=None):
        """
        Helper to run one pass of the action loop.
        This version has the correct logical structure to prevent UnboundLocalError.
        """
        all_actions = (
            target_list if target_list is not None else self.action_handlers.keys()
        )

        def get_priority(key):
            if key in self.priority_overrides:
                return self.priority_overrides[key]
            return self.action_handlers[key].get("priority", 0)

        sorted_actions = sorted(all_actions, key=get_priority, reverse=True)

        for image_key in sorted_actions:
            data = self.action_handlers.get(image_key)
            if not data or state_to_check not in data.get("states", []):
                continue

            if state_to_check in data["states"]:
                custom_confidence = data.get("confidence")
                purpose = f"State: {state_to_check}"
                match_info = self.find_image_on_screenshot(
                    screenshot,
                    image_key,
                    purpose=purpose,
                    confidence_override=custom_confidence,
                )

                if match_info is None:
                    dummy_result = {
                        "confidence": 0,
                        "threshold": custom_confidence or 0.8,
                    }
                    if self.detection_logger:
                        self.detection_logger.log_detection(
                            f"State: {state_to_check}", image_key, dummy_result
                        )
                    continue

                is_match = match_info["confidence"] >= match_info["threshold"]
                purpose = f"State: {state_to_check}"
                if self.detection_logger:
                    self.detection_logger.log_detection(purpose, image_key, match_info)

                if is_match:
                    priority = get_priority(image_key)
                    self.log(
                        f"[{state_to_check} | Prio: {priority}] Performed '{image_key}'."
                    )
                    data["action"](image_key, match_info, data)
                    return True
        return False

    def action_click(self, image_key, match_info, data):
        """
        A meticulous, unified, data-driven action handler.
        It performs simple clicks, contextual clicks, and triggers
        a variety of post-click actions based on its 'data' payload.
        """
        self.log(f"--- Executing Action for: '{image_key}' ---")
        # --- Act I: FIND the click coordinates ---
        retries = data.get("retries", 0)
        retry_delay = data.get("retry_delay", 1.0)
        click_pos = match_info["location"]

        if "find" in data:
            find_plan = data["find"]
            find_method = find_plan.get("method")
            find_target = find_plan.get("image")

            if not find_method or not find_target:
                self.log(
                    f"Error: Incomplete 'find' plan for action '{image_key}'. Aborting."
                )
                return

            self.log(
                f"...find phase: Using method '{find_method}' to find '{find_target}'"
            )

            try:
                if find_method == "closest":
                    # This logic is now correctly wrapped in a try/except block
                    all_targets = list(
                        pyautogui.locateAllOnScreen(
                            os.path.join(IMAGE_DIR, find_target),
                            region=self.game_region,
                            confidence=0.75,
                        )
                    )
                    if all_targets:
                        # The distance calculation uses the original trigger image's location for context
                        anchor_location = match_info["location"]
                        click_pos = pyautogui.center(
                            min(
                                all_targets,
                                key=lambda box: (
                                    (pyautogui.center(box).x - anchor_location[0]) ** 2
                                    + (pyautogui.center(box).y - anchor_location[1])
                                    ** 2
                                ),
                            )
                        )
                    else:
                        self.log(
                            f"...find phase failed: Could not locate any instances of '{find_target}'."
                        )
                        return  # Abort the action if the sub-image isn't found

            except pyautogui.ImageNotFoundException:
                self.log(
                    f"...find phase failed: ImageNotFoundException while searching for '{find_target}'."
                )
                return  # Abort the action

            except Exception as e:
                self.log(f"An unexpected error occurred during find phase: {e}")
                return False
        # --- Act II: EXECUTE the click ---
        total_clicks = retries + 1
        for attempt in range(total_clicks):
            self.log(
                f"...executing click at {click_pos} (Click {attempt + 1}/{total_clicks})."
            )
            self.ahk_command(
                f"click,{click_pos[0]},{click_pos[1]},{self.game_window_title}"
            )

            if attempt < retries:
                time.sleep(retry_delay)
        else:
            self.log(f"...executing simple click at {click_pos}.")
            self.ahk_command(
                f"click,{click_pos[0]},{click_pos[1]},{self.game_window_title}"
            )
            time.sleep(0.2)

        # --- Act III: Run POST-CLICK HOOKS ---
        post_hooks = data.get("post_hooks", [])
        if post_hooks:
            data["_trigger_key"] = image_key
            for hook_name in post_hooks:
                hook_method = getattr(self, hook_name, None)
                if callable(hook_method):
                    hook_method(data)
                else:
                    self.log(f"Warning: Could not find or call hook '{hook_name}'.")

        self.log(f"--- Action for '{image_key}' Complete ---")
        return True

    def hook_reset_reroll(self, data=None):
        """
        A dedicated hook to reset all statistics when a new reroll attempt begins.
        This is the primary mechanism for separating account data.
        """
        self.reroll_count += 1
        self.log(f"======= Starting Reroll Attempt #{self.reroll_count} =======")
        self.reset_target_tally()

    def hook_handle_browser(self, data):
        """
        A post-click hook to handle a browser pop-up.
        UPGRADED: Uses a more reliable active-window detection method.
        """
        self.log("...post-hook: Handling browser pop-up...")

        try:
            # Get the handle of our game window BEFORE the pop-up appears.
            game_window = gw.getWindowsWithTitle(self.game_window_title)[0]
            if not game_window:
                self.log(
                    "...error: Could not get game window handle for browser detection."
                )
                return
            time.sleep(0.2)

            start_time, timeout = time.time(), 5
            intruder_window = None

            while time.time() - start_time < timeout:
                active_window = gw.getActiveWindow()
                if active_window and active_window._hWnd != game_window._hWnd:
                    self.log(
                        f"...detected intrusive active window: '{active_window.title}'."
                    )
                    intruder_window = active_window
                    break

                time.sleep(0.25)

            if intruder_window:
                self.log(f"...closing '{intruder_window.title}'")
                try:
                    intruder_window.close()
                except Exception as e:
                    self.log(f"...intruder_window.close() failed with error: {e}")
                time.sleep(0.5)
            else:
                self.log(
                    "...post-hook warning: Timed out waiting for an intrusive window to become active."
                )

        except IndexError:
            self.log(
                "...error: Could not find game window to compare against. Cannot detect browser."
            )
        except Exception as e:
            self.log(f"ERROR during browser handling hook: {e}")
        finally:
            self.restore_game_focus()
            self.set_cooldown(0.5)

    def hook_change_state(self, data):
        """
        A post-click hook to transition to a new state.
        UPGRADED: Now supports an optional post-transition delay.
        """
        new_state = data.get("next_state")
        if new_state:
            self.log(f"--- STATE CHANGE: {self.current_state} -> {new_state} ---")
            self.current_state = new_state
            time.sleep(0.2)

    def hook_align_game_window(self, data=None):
        """A hook to explicitly call the App's align_fitted_window function."""
        if self.app_instance:
            self.log("...hook: Attempting to align game window to GUI frame.")
            self.app_instance.align_fitted_window()

    def hook_restore_game_focus(self, data=None):
            """A simple hook to call the restore_game_focus method."""
            self.restore_game_focus()

    def hook_check_pull_results(self, data=None): 

        match_info = data.get("match_info")
        if not match_info: return False 

        current_box = match_info.get("box")
        if not current_box: return False 

        if current_box == self.last_pull_results_box:
            return True


        self.log("...hook: Checking pull results...")
        self.pull_count_current_reroll += 1
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        captured_screenshot_path = os.path.join(HOOK_DIR, f"pull_result_shot_{timestamp}.png")
        try:
            pyautogui.screenshot(region=self.game_region).save(captured_screenshot_path)
            self.log(f"...Captured pull results screenshot: {captured_screenshot_path}")
        except Exception as e:
            self.log(f"ERROR: Could not capture pull results screenshot for evaluation: {e}")
            self.is_successful_account = False
            return False 


        pull_was_noteworthy = self.evaluate_pull_results(captured_screenshot_path)
        if not pull_was_noteworthy:
            try:
                if os.path.exists(captured_screenshot_path):
                    os.remove(captured_screenshot_path)
                    self.log(f"...Deleted raw screenshot for non-noteworthy pull: {captured_screenshot_path}")
            except Exception as e:
                self.log(f"WARNING: Could not delete raw screenshot '{captured_screenshot_path}': {e}")
        return pull_was_noteworthy

    def hook_run_sequence(self, data):
        """
        Executes a highly flexible, data-driven sequence of actions.
        Consolidates multiple old action types into the powerful 'perform_action'.
        """
        sequence_plan = data.get("sequence", [])
        overrides = data.get("priority_overrides", {})
        next_state = data.get("next_state")

        if not sequence_plan:
            self.log("...managed sequence hook called, but no sequence plan found.")
            return

        self.log("--- Starting Managed Sequence ---")
        try:
            if overrides:
                self.log(f"...applying temporary priority overrides: {overrides}")
                self.priority_overrides.update(overrides)

            sequence_succeeded = True
            for i, step in enumerate(sequence_plan):
                action_type = step.get("action")
                description = step.get("description", f"'{action_type}'")
                self.log(f"...Executing Step {i + 1}: {description}")

                step_succeeded = None

                if action_type == "type_text":
                    text_to_type = step.get("text")
                    if text_to_type:
                        final_text = (
                            self.faker.name().replace(" ", "")[:10]
                            if text_to_type.lower() == "{random}"
                            else text_to_type
                        )
                        self.log(f"...typing configured text: {final_text}")
                        self.ahk_command(f"type,{final_text},{self.game_window_title}")
                        time.sleep(0.1)
                        step_succeeded = True

                elif action_type == "perform_action":
                    timeout = step.get("timeout", 30)
                    on_find_conditions = step.get("on_find", [])
                    on_timeout_behavior = step.get("on_timeout", "fail")
                    delay_before_step = step.get("delay_before", 0)

                    if delay_before_step > 0:
                        self.log(
                            f"...waiting for {delay_before_step}s before step begins."
                        )
                        time.sleep(delay_before_step)

                    start_time = time.time()
                    while time.time() - start_time < timeout:
                        screenshot = pyautogui.screenshot(region=self.game_region)

                        candidate_matches = []
                        for condition in on_find_conditions:
                            image_to_find = condition.get("image")
                            if not image_to_find: continue

                            current_condition_priority = condition.get("priority", 0)
                            match_info = self.find_image_on_screenshot(screenshot, image_to_find, **condition)
                            
                            if match_info:
                                candidate_matches.append({
                                    "condition": condition,
                                    "match_info": match_info,
                                    "priority": current_condition_priority,
                                    "confidence": match_info["confidence"]
                                })
                        
                        # Sort candidates from best to worst (by priority, then confidence)
                        candidate_matches.sort(key=lambda m: (m['priority'], m['confidence']), reverse=True)

                        # --- STAGE 2: VALIDATE CANDIDATES ONE BY ONE ---
                        chosen_action = None
                        for candidate in candidate_matches:
                            condition = candidate['condition']
                            match_info = candidate['match_info']
                            is_valid = True # Assume the candidate is valid until proven otherwise

                            # Check for the new 'exclude_if_near' rule
                            if "exclude_if_near" in condition:
                                exclusion_list = condition["exclude_if_near"]
                                if not isinstance(exclusion_list, list):
                                    exclusion_list = [exclusion_list] # Allow single string or list

                                for forbidden_image_key in exclusion_list:
                                    # Search for the best instance of the forbidden image on screen
                                    forbidden_match_info = self.find_image_on_screenshot(screenshot, forbidden_image_key, confidence_override=0.7)
                                    
                                    if forbidden_match_info:
                                        if self._boxes_are_near(match_info['box'], forbidden_match_info['box']):
                                            self.log(f"...Candidate '{condition['image']}' rejected. Found forbidden image '{forbidden_image_key}' nearby.")
                                            is_valid = False
                                            break 
                            
                            if not is_valid:
                                continue 
                            
                            chosen_action = candidate
                            break

                        if chosen_action:
                            condition = chosen_action["condition"]
                            match_info = chosen_action["match_info"]
                            image_to_find = condition.get("image")
                            do_action = condition.get("do", "click")
                            if not isinstance(do_action, list):
                                do_action = [do_action]
                            then_action = condition.get("then", "end_step_success")

                            self.log(
                                f"...condition met for '{image_to_find}'. Doing: {str(do_action)}, Then: {then_action}"
                            )
                            click_pos = match_info["location"]

                            if "find_target" in condition:
                                try:
                                    all_targets = list(
                                        pyautogui.locateAllOnScreen(
                                            os.path.join(
                                                IMAGE_DIR, condition["find_target"]
                                            ),
                                            region=self.game_region,
                                            confidence=0.75,
                                        )
                                    )
                                    if all_targets:
                                        closest = min(
                                            all_targets,
                                            key=lambda box: (
                                                (
                                                    pyautogui.center(box).x
                                                    - match_info["location"][0]
                                                )
                                                ** 2
                                                + (
                                                    pyautogui.center(box).y
                                                    - match_info["location"][1]
                                                )
                                                ** 2
                                            ),
                                        )
                                        click_pos = pyautogui.center(closest)
                                    else:
                                        self.log(
                                            f"...WARN: Found anchor '{image_to_find}' but no click target '{condition['find_target']}'."
                                        )
                                        continue
                                except Exception as e:
                                    self.log(f"...ERROR finding target: {e}")
                                    continue


                            for sda in do_action:
                                if sda == "click":
                                    for _ in range(2):
                                        self.ahk_command(
                                            f"click,{click_pos[0]},{click_pos[1]},{self.game_window_title}"
                                        )
                                        time.sleep(0.1)
                                    time.sleep(0.2)
                                elif isinstance(sda, dict) and "mash" in sda:
                                    self.restore_game_focus()
                                    mash_params = sda["mash"]
                                    for _ in range(mash_params.get("times", 10)):
                                        self.ahk_command(
                                            f"click,{click_pos[0]},{click_pos[1]},{self.game_window_title}"
                                        )
                                        time.sleep(mash_params.get("delay", 0.2))

                                elif isinstance(sda, dict) and "run_hook" in sda:
                                        hook_name = sda["run_hook"]
                                        hook_method = getattr(self, hook_name, None)
                                        if callable(hook_method):
                                            self.log(f"...running hook: '{hook_name}'")
                                            hook_data = {"match_info": match_info}
                                            hook_method(hook_data)
                                        else:
                                            self.log(f"...ERROR: Could not find or call hook '{hook_name}'")

                                elif sda == "handle_browser":
                                    self.ahk_command(
                                        f"click,{click_pos[0]},{click_pos[1]},{self.game_window_title}"
                                    )
                                    self.hook_handle_browser({})
                                    time.sleep(0.1)
                                elif sda == "none":
                                    pass

                            delay_after_action = condition.get("delay_after", 0.8)
                            if delay_after_action > 0:
                                time.sleep(delay_after_action)


                            then_action = condition.get("then", "end_step_success") 

                            if then_action == "end_step_success":
                                step_succeeded = True
                                break
                            elif then_action == "end_step_fail":
                                step_succeeded = False
                                break
                            elif then_action == "restart_step":
                                continue

                        time.sleep(0.1)


                if step_succeeded is None:
                    if on_timeout_behavior == "succeed":
                        step_succeeded = True
                    else:
                        step_succeeded = False

                if not step_succeeded and not step.get("optional", False):
                    self.log(
                        f"Sequence FAILED at mandatory step {i + 1} ({description}). Aborting."
                    )
                    sequence_succeeded = False
                    break
                elif not step_succeeded and step.get("optional", False):
                    self.log(
                        f"...Optional step {i + 1} ({description}) failed or was skipped. Continuing."
                    )

            if sequence_succeeded:
                self.log("--- Managed Sequence Completed Successfully ---")
                if next_state:
                    self.log(
                        f"--- STATE CHANGE: {self.current_state} -> {next_state} ---"
                    )
                    self.current_state = next_state
        finally:
            if overrides:
                self.log(f"...clearing temporary priority overrides.")
                self.priority_overrides.clear()

    def find_image_on_screenshot(
        self, screenshot, image_key, purpose="General Check", **kwargs
    ):
        """
        Finds the best match on a screenshot, using dynamic parameters from **kwargs.
        This is the definitive, refactored version.
        """
        self.pause_event.wait()
        if not self.running:
            return None

        action_data = self.action_handlers.get(image_key, {})
        confidence_override = kwargs.get("confidence")
        search_region = action_data.get("search_region")

        if confidence_override is not None:
            confidence_to_use = confidence_override
        else:
            confidence_to_use = self.action_handlers.get(image_key, {}).get(
                "confidence", 0.8
            )

        base_path = os.path.join(IMAGE_DIR, image_key)
        image_paths = []
        if os.path.isdir(base_path):
            self._rename_files(base_path)
            image_paths = [
                os.path.join(base_path, f)
                for f in os.listdir(base_path)
                if f.lower().endswith((".png", ".jpg", ".jpeg"))
            ]
        elif os.path.isfile(base_path):
            image_paths.append(base_path)

        if not image_paths:
            return None

        haystack_image_full = screenshot
        search_origin_x, search_origin_y = 0, 0
        haystack_image = haystack_image_full

        if search_region:
            try:

                px, py, pw, ph = search_region


                haystack_w, haystack_h = haystack_image_full.size


                x_pix = int(px * haystack_w)
                y_pix = int(py * haystack_h)
                w_pix = int(pw * haystack_w)
                h_pix = int(ph * haystack_h)
                

                haystack_image = haystack_image_full.crop(
                    (x_pix, y_pix, x_pix + w_pix, y_pix + h_pix)
                )


                search_origin_x, search_origin_y = x_pix, y_pix
            except Exception as e:
                self.log(
                    f"Error processing proportional search_region {search_region}: {e}"
                )
                haystack_image = haystack_image_full

        haystack_cv = cv2.cvtColor(np.array(haystack_image), cv2.COLOR_RGB2BGR)
        best_match = {
            "confidence": -1,
            "location": None,
            "template_name": "",
            "box": None,
            "needle_image": None,
        }

        for image_path in image_paths:
            try:
                template_img_raw = cv2.imread(image_path, cv2.IMREAD_UNCHANGED)
                if template_img_raw is None:
                    continue
                needle_image = (
                    cv2.cvtColor(template_img_raw, cv2.COLOR_BGRA2BGR)
                    if template_img_raw.shape[2] == 4
                    else template_img_raw
                )
                needle_h, needle_w = needle_image.shape[:2]

                if needle_h > haystack_image.height or needle_w > haystack_image.width:
                    continue

                result = cv2.matchTemplate(
                    haystack_cv, needle_image, cv2.TM_CCOEFF_NORMED
                )
                _, max_val, _, max_loc = cv2.minMaxLoc(result)

                if max_val > best_match["confidence"]:
                    best_match["confidence"] = max_val
                    best_match["template_name"] = os.path.basename(image_path)
                    best_match["needle_image"] = needle_image

                    box_left = self.game_region[0] + search_origin_x + max_loc[0]
                    box_top = self.game_region[1] + search_origin_y + max_loc[1]
                    center_x = box_left + needle_w // 2
                    center_y = box_top + needle_h // 2

                    best_match["location"] = (center_x, center_y)
                    best_match["box"] = (box_left, box_top, needle_w, needle_h)

            except Exception as e:
                self.log(
                    f"Error processing image '{os.path.basename(image_path)}': {e}"
                )
                continue

        self.debug_queue.put(
            {
                "image_name": image_key,
                "template_name": best_match["template_name"],
                "needle_image": best_match["needle_image"],
                "confidence": best_match["confidence"],
                "threshold": confidence_to_use,
            }
        )

        log_result_dict = {
            "confidence": best_match["confidence"],
            "threshold": confidence_to_use,
        }
        if self.detection_logger:
            self.detection_logger.log_detection(purpose, image_key, log_result_dict)

        if best_match["confidence"] >= confidence_to_use:
            del best_match["needle_image"]
            best_match["threshold"] = confidence_to_use
            return best_match
        else:
            return None

    def reset_target_tally(self):
        self.pull_count_current_reroll = 0
        for target in self.targets_config.values():
            target["found"] = 0
        self.cumulative_score = 0.0
        self.log("Target tally reset for new attempt.")

    def restore_game_focus(self):
        """
        Forcefully activates the game window and WAITS until it is verified active.
        """
        self.log("Restoring and VERIFYING game window focus...")
        try:
            game_window = gw.getWindowsWithTitle(self.game_window_title)[0]
            if not game_window:
                self.log("Could not find game window to restore focus.")
                return

            start_time = time.time()
            timeout = 5
            while time.time() - start_time < timeout:
                if game_window.isMinimized:
                    game_window.restore()
                game_window.activate()
                active_window = gw.getActiveWindow()
                if active_window and active_window._hWnd == game_window._hWnd:
                    self.log(
                        "SUCCESS: Game window focus has been restored and verified."
                    )
                    return
                time.sleep(0.3)
            self.log("WARNING: Timed out waiting for game window to regain focus.")

        except Exception as e:
            self.log(f"An error occurred while restoring focus: {e}")


# =============================================================================
# --- The Professional GUI Application (CORRECTED VERSION) ---
# =============================================================================
class App:
    def __init__(self, root):
        self.root = root
        self.root.withdraw()
        self.main_window = tk.Toplevel(root)

        self._drag_start_x, self._drag_start_y = 0, 0
        self._is_moving = False
        self.log_queue = queue.Queue()
        self.debug_queue = queue.Queue()
        self.config = load_config()
        app_instance=self
        self.base_res_width, self.base_res_height = 1280, 720
        base_res_str = self.config.get("BaseResolution", "1280x720")
        try:
            self.base_res_width, self.base_res_height = map(
                int, base_res_str.split("x")
            )

            if self.base_res_height == 0:
                raise ValueError("BaseResolution height cannot be zero.")
            self.game_aspect_ratio = self.base_res_width / self.base_res_height
            self.log_message(
                f"Derived game aspect ratio from BaseResolution: {self.base_res_width}:{self.base_res_height} ({self.game_aspect_ratio:.2f})"
            )
        except ValueError:
            self.log_message(
                f"WARNING: Invalid BaseResolution '{base_res_str}' in config.txt. Defaulting to 1280x720 and deriving aspect ratio."
            )
            self.base_res_width, self.base_res_height = 1280, 720
            self.game_aspect_ratio = 1280 / 720

        self.setup_window()
        self.fitted_window = None

        self.macro_thread = None
        self.targets_config, self.target_widgets = {}, {}

        self.create_widgets()
        self.setup_hotkeys()
        self.main_window.after(250, self.auto_fit_window_on_startup)

        self.process_log_queue()
        self.process_debug_queue()

    def setup_window(self):
        """Configures the main window to be transparent and frameless."""
        self.main_window.title("Macro")
        initial_width = self.base_res_width + 350
        initial_height = max(self.base_res_height + 50, 600)
        self.main_window.geometry(f"{initial_width}x{initial_height}")
        self.main_window.minsize(800, 600)
        self.main_window.config(bg=TRANSPARENCY_COLOR)
        self.main_window.wm_attributes("-transparentcolor", TRANSPARENCY_COLOR)
        self.main_window.wm_attributes("-topmost", 1)

        # The "fake frameless" logic is still correct.
        self.main_window.update_idletasks()
        hwnd = win32gui.GetParent(self.main_window.winfo_id())
        style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
        style &= ~(win32con.WS_CAPTION | win32con.WS_THICKFRAME)
        win32gui.SetWindowLong(hwnd, win32con.GWL_STYLE, style)
        win32gui.SetWindowPos(
            hwnd,
            None,
            0,
            0,
            0,
            0,
            win32con.SWP_FRAMECHANGED
            | win32con.SWP_NOMOVE
            | win32con.SWP_NOSIZE
            | win32con.SWP_NOZORDER
            | win32con.SWP_NOOWNERZORDER,
        )

        self.main_window.bind("<Configure>", self.on_window_configure)
        self.main_window.bind("<ButtonRelease-1>", self.on_drag_release)

    def create_widgets(self):
        """Creates and packs all GUI elements."""
        self.create_custom_title_bar()
        main_frame = tk.Frame(self.main_window, bg=TRANSPARENCY_COLOR)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        self.macro_canvas = tk.Canvas(
            main_frame,
            bg=TRANSPARENCY_COLOR,
            highlightthickness=2,
            highlightbackground=BORDER_COLOR,
        )
        self.macro_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        control_panel = tk.Frame(main_frame, bg=CONTROL_PANEL_BG, width=350)
        control_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))
        control_panel.pack_propagate(False)

        self.macro_controls(control_panel)
        self.create_debugger_display(control_panel)
        self.create_target_controls(control_panel)
        self.create_reporting_controls(control_panel)
        self.create_run_controls(control_panel)
        self.create_log_display(control_panel)


    def create_custom_title_bar(self):
        title_bar = tk.Frame(self.main_window, bg=TITLE_BAR_BG, relief="raised", bd=0)
        title_bar.pack(fill=tk.X)

        tk.Label(
            title_bar,
            text="Macro",
            bg=TITLE_BAR_BG,
            fg=CONTROL_PANEL_FG,
        ).pack(side=tk.LEFT, padx=10)

        close_button = tk.Button(
            title_bar,
            text="✕",
            command=self.on_close,
            bg=TITLE_BAR_BG,
            fg=CONTROL_PANEL_FG,
            relief="flat",
            activebackground="red",
            bd=0,
            font=("", 10),
        )
        close_button.pack(side=tk.RIGHT, padx=5, pady=2)

        title_bar.bind("<ButtonPress-1>", self.start_move)
        title_bar.bind("<B1-Motion>", self.do_move)

    def create_debugger_display(self, parent):
        frame = tk.LabelFrame(
            parent,
            text="Live Detection Status",
            bg=CONTROL_PANEL_BG,
            fg=CONTROL_PANEL_FG,
            padx=10,
            pady=5,
        )
        frame.pack(fill=tk.X, padx=10, pady=(5, 5))

        # Canvas to show the image being searched for
        self.debug_needle_canvas = tk.Canvas(
            frame, width=200, height=50, bg="black", highlightthickness=0
        )
        self.debug_needle_canvas.pack(pady=(0, 5))

        # Label for the text info
        self.debug_info_label = tk.Label(
            frame,
            text="Status: Idle",
            bg=CONTROL_PANEL_BG,
            fg="yellow",
            font=("Segoe UI", 10),
        )
        self.debug_info_label.pack()

    def process_debug_queue(self):
        try:
            debug_data = self.debug_queue.get_nowait()

            if "error" in debug_data:
                self.debug_info_label.config(
                    text=f"ERROR: {debug_data['error']}", fg="red"
                )
                return

            if "needle_image" in debug_data and debug_data["needle_image"] is not None:
                needle_img_bgr = debug_data["needle_image"]
                needle_img_rgb = cv2.cvtColor(needle_img_bgr, cv2.COLOR_BGR2RGB)
                needle_pil = Image.fromarray(needle_img_rgb)

                self.needle_tk = ImageTk.PhotoImage(needle_pil)  # Keep a reference
                self.debug_needle_canvas.config(
                    width=self.needle_tk.width(), height=self.needle_tk.height()
                )
                self.debug_needle_canvas.create_image(
                    0, 0, anchor="nw", image=self.needle_tk
                )

            # Update the confidence text and color
            image_name = debug_data["image_name"]
            confidence = debug_data["confidence"] * 100
            threshold = debug_data["threshold"] * 100

            color = "lightgreen" if confidence >= threshold else "salmon"
            status_text = f"Searching: '{image_name}'\nBest Match: {confidence:.2f}%"
            self.debug_info_label.config(text=status_text, fg=color)

        except queue.Empty:
            pass  # It's normal for this queue to be empty most of the time
        finally:
            self.main_window.after(50, self.process_debug_queue)

    def start_move(self, event):
        self._drag_start_x, self._drag_start_y = event.x, event.y
        self._is_moving = True  # Set flag when drag starts

    def do_move(self, event):
        """Moves the custom window, and the fitted window should follow."""
        if self._is_moving:  # Only move if drag is active
            dest_x = self.main_window.winfo_x() + event.x - self._drag_start_x
            dest_y = self.main_window.winfo_y() + event.y - self._drag_start_y
            self.main_window.geometry(f"+{dest_x}+{dest_y}")

    def on_drag_release(self, event):
        """When the drag is finished, reset flag and re-align."""
        self._drag_start_x, self._drag_start_y = 0, 0  # Reset drag offset
        self._is_moving = False
        if self.fitted_window:
            self.align_fitted_window()  # Final snap to ensure perfect alignment

    def on_window_configure(self, event):
        """
        Called when the main window is moved or resized.
        Ensures the fitted game window re-aligns and scales proportionally.
        """

        if event.widget == self.main_window and not self._is_moving:
            if self.fitted_window:
                self.align_fitted_window()

    def align_fitted_window(self):
        """
        Helper function to move and proportionally resize the fitted window
        to align with the macro_canvas.
        """
        if not self.fitted_window:
            return False
        try:
            self.main_window.update_idletasks() 

            canvas_x_root = self.macro_canvas.winfo_rootx()
            canvas_y_root = self.macro_canvas.winfo_rooty()
            canvas_w = self.macro_canvas.winfo_width()
            canvas_h = self.macro_canvas.winfo_height()


            canvas_w = max(canvas_w, 100)
            canvas_h = max(canvas_h, 100)

            current_canvas_aspect = canvas_w / canvas_h

            if current_canvas_aspect > self.game_aspect_ratio:
                # Canvas is too wide, constrained by height
                target_h = canvas_h
                target_w = int(target_h * self.game_aspect_ratio)
            else:
                # Canvas is too tall or perfect, constrained by width
                target_w = canvas_w
                target_h = int(target_w / self.game_aspect_ratio)

            # Ensure target dimensions are at least 1 pixel
            target_w = max(1, target_w)
            target_h = max(1, target_h)

            self.fitted_window.resizeTo(target_w, target_h)

            # Center the game window within the canvas if it's not filling it
            offset_x = (canvas_w - target_w) // 2
            offset_y = (canvas_h - target_h) // 2

            self.fitted_window.moveTo(
                canvas_x_root + offset_x, canvas_y_root + offset_y
            )
            return True 
        except Exception as e:
            self.log_message(f"Error re-aligning window: {e}. It may have been closed.")
            self.fitted_window = None
            return False

    def fit_selected_window(self, target_win):
        if not target_win.isActive:
            target_win.activate()
        time.sleep(0.5)
        self.fitted_window = target_win
        self.log_message(f"Fitting '{self.fitted_window.title}'...")
        try:
            self.align_fitted_window()
            self.log_message("Success! Window fitted.")
            self.toggle_controls(fitted=True)
        except Exception as e:
            self.log_message(f"Error fitting window: {e}")
            self.fitted_window = None

    def open_window_picker(self):
        picker = tk.Toplevel(self.main_window)
        picker.title("Window Picker")
        picker.transient(self.main_window)
        picker.grab_set()
        tk.Label(picker, text="Select a window to fit:").pack(pady=5)
        listbox = Listbox(picker)
        listbox.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        windows_map = {
            win.title: win
            for win in gw.getAllWindows()
            if win.title and win.visible and win.title != self.main_window.title()
        }
        for title in sorted(windows_map.keys()):
            listbox.insert(tk.END, title)

        def on_select(event=None):
            selections = listbox.curselection()
            if selections:
                selection = listbox.get(selections[0])
                self.fit_selected_window(windows_map[selection])
                picker.destroy()

        tk.Button(picker, text="Fit Selected", command=on_select).pack(pady=5)
        listbox.bind("<Double-Button-1>", on_select)

    def auto_fit_window_on_startup(self):
        """Checks config for a window title and attempts to fit it automatically."""
        title_to_find = self.config.get("GameWindowTitle")
        if not title_to_find:
            self.log_message(
                "No 'GameWindowTitle' in config.txt. Manual fitting required."
            )
            return

        self.log_message(f"Attempting to auto-fit window: '{title_to_find}'...")
        try:
            target_windows = gw.getWindowsWithTitle(title_to_find)
            if target_windows:
                self.fit_selected_window(target_windows[0])
            else:
                self.log_message(
                    f"Window '{title_to_find}' not found. Please start it and fit manually."
                )
        except Exception as e:
            self.log_message(f"Error during auto-fit: {e}")

    def start_macro(self):
        if not self.targets_config:
            messagebox.showerror(
                "Error", "No targets added. Please add at least one target image."
            )
            return
        if not self.webhook_entry.get().startswith("https://discord.com/api/webhooks/"):
            messagebox.showwarning(
                "Warning",
                "The Discord Webhook URL appears to be invalid. Notifications may fail.",
            )

        if not self.fitted_window or not self.fitted_window.title:
            messagebox.showerror(
                "Error", "No game window is fitted. Please fit a window first."
            )
            return

        game_window_title = self.fitted_window.title
        self.toggle_controls(macro_running=True)
        self.log_message("--- MACRO STARTED ---")
        self.main_window.update_idletasks()
        region = (
            self.macro_canvas.winfo_rootx(),
            self.macro_canvas.winfo_rooty(),
            self.macro_canvas.winfo_width(),
            self.macro_canvas.winfo_height(),
        )

        self.macro_thread = MacroWorker(
            log_queue=self.log_queue,
            game_region=region,
            debug_queue=self.debug_queue,
            targets_config=self.targets_config,
            webhook_url=self.webhook_entry.get(),
            discord_id=self.discord_id_entry.get(),
            ahk_path=AutoHotkeyPath,
            game_window_title=game_window_title,
            config=self.config,
            app_instance=self
        )
        self.macro_thread.start()

    def on_close(self):
        """Initiates a clean shutdown of all threads and processes."""
        self.log_message("--- EXIT INITIATED ---")

        # 1. Unhook global hotkeys to prevent zombie threads
        try:
            keyboard.unhook_all()
            self.log_message("Global hotkeys unhooked.")
        except Exception as e:
            self.log_message(f"Could not unhook hotkeys: {e}")

        # 2. Signal the macro thread to stop
        if self.macro_thread and self.macro_thread.is_alive():
            self.stop_macro()  # This will signal the thread and update buttons
            self.log_message("Waiting for macro thread to terminate...")
            self.check_if_stopped_and_close()  # Start the verification loop
        else:
            self.root.destroy()  # No thread running, exit immediately

    def check_if_stopped_and_close(self):
        """Periodically checks if the worker thread is done, then closes."""
        if self.macro_thread and self.macro_thread.is_alive():
            self.main_window.after(100, self.check_if_stopped_and_close)
        else:
            self.log_message("All processes terminated. Exiting.")
            self.root.destroy()

    def process_log_queue(self):
        try:
            while True:
                self.display_log_message(self.log_queue.get_nowait())
        # --- CHANGE: Schedule the check on the correct window.
        except queue.Empty:
            self.main_window.after(100, self.process_log_queue)

    def setup_hotkeys(self):
        try:
            keyboard.add_hotkey("f1", self.handle_start_hotkey)
            keyboard.add_hotkey("f2", self.handle_pause_resume_hotkey)
            self.log_message(
                "Global hotkeys F1 (Start) and F2 (Pause/Resume) are active."
            )
        except ImportError:
            self.log_message("WARNING: 'keyboard' library not found. Hotkeys disabled.")

    def handle_start_hotkey(self):
        if self.start_button["state"] == tk.NORMAL:
            self.start_button.invoke()

    def handle_pause_resume_hotkey(self):
        if self.pause_button["state"] == tk.NORMAL:
            self.pause_button.invoke()

    def toggle_pause_resume(self):
        if self.macro_thread and self.macro_thread.is_alive():
            if self.macro_thread.paused:
                self.macro_thread.resume()
                self.pause_button.config(text="Pause (F2)", bg="sandy brown")
            else:
                self.macro_thread.pause()
                self.pause_button.config(text="Resume (F2)", bg="yellow")

    # --- NO CHANGES in these methods, they are included for completeness of the class ---
    def macro_controls(self, parent):
        frame = tk.LabelFrame(
            parent,
            text="Resize & Fit",
            bg=CONTROL_PANEL_BG,
            fg=CONTROL_PANEL_FG,
            padx=10,
            pady=10,
        )
        frame.pack(fill=tk.X, padx=10, pady=10)
        self.fit_button = tk.Button(
            frame, text="Select Window", command=self.open_window_picker
        )
        self.fit_button.pack(fill=tk.X)
        self.release_button = tk.Button(
            frame, text="Release Window", command=self.release_window, state=tk.DISABLED
        )
        self.release_button.pack(fill=tk.X, pady=(5, 0))

    def create_reporting_controls(self, parent):
        frame = tk.LabelFrame(
            parent,
            text="Reporting",
            bg=CONTROL_PANEL_BG,
            fg=CONTROL_PANEL_FG,
            padx=10,
            pady=10,
        )
        frame.pack(fill=tk.X, padx=10, pady=(10, 0))
        tk.Label(
            frame, text="Discord Webhook URL:", bg=CONTROL_PANEL_BG, fg=CONTROL_PANEL_FG
        ).pack(anchor="w")
        self.webhook_entry = tk.Entry(frame)
        self.webhook_entry.pack(fill=tk.X)
        self.webhook_entry.insert(0, self.config.get("Webhook", ""))
        tk.Label(
            frame,
            text="Discord User ID (for pings):",
            bg=CONTROL_PANEL_BG,
            fg=CONTROL_PANEL_FG,
        ).pack(anchor="w", pady=(5, 0))
        self.discord_id_entry = tk.Entry(frame)
        self.discord_id_entry.pack(fill=tk.X)
        self.discord_id_entry.insert(0, self.config.get("DiscordID", ""))

    def create_run_controls(self, parent):
        frame = tk.LabelFrame(
            parent,
            text="Run",
            bg=CONTROL_PANEL_BG,
            fg=CONTROL_PANEL_FG,
            padx=10,
            pady=10,
        )
        frame.pack(fill=tk.X, padx=10, pady=10)
        self.start_button = tk.Button(
            frame,
            text="Start (F1)",
            command=self.start_macro,
            bg="pale green",
            state=tk.DISABLED,
        )
        self.start_button.pack(fill=tk.X)

        self.pause_button = tk.Button(
            frame,
            text="Pause (F2)",
            command=self.toggle_pause_resume,
            bg="sandy brown",
            state=tk.DISABLED,
        )
        self.pause_button.pack(fill=tk.X, pady=(5, 0))

    def create_log_display(self, parent):
        self.log_text = scrolledtext.ScrolledText(
            parent,
            height=10,
            wrap=tk.WORD,
            state=tk.DISABLED,
            bg="gray15",
            fg=CONTROL_PANEL_FG,
            relief="sunken",
            bd=1,
        )
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

    def release_window(self):
        self.log_message("Window released.")
        self.fitted_window = None
        self.toggle_controls(fitted=False)

    def stop_macro(self):
        if self.macro_thread and self.macro_thread.is_alive():
            self.macro_thread.running = False
            self.log_message("--- STOPPING MACRO (please wait) ---")
        self.toggle_controls(macro_running=False)

    def toggle_controls(self, fitted=None, macro_running=None):
        if fitted is not None:
            self.fit_button.config(state=tk.DISABLED if fitted else tk.NORMAL)
            self.release_button.config(state=tk.NORMAL if fitted else tk.DISABLED)
            self.start_button.config(state=tk.NORMAL if fitted else tk.DISABLED)
            self.add_folder_button.config(state=tk.NORMAL)

        if macro_running is not None:
            state_if_running = tk.DISABLED
            state_if_stopped = tk.NORMAL
            is_fitted = self.fitted_window is not None

            self.pause_button.config(
                state=state_if_stopped if macro_running else state_if_running
            )
            self.start_button.config(
                state=state_if_running
                if macro_running
                else (state_if_stopped if is_fitted else state_if_running)
            )

            self.fit_button.config(state=state_if_running)
            self.release_button.config(
                state=state_if_running
                if macro_running
                else (state_if_stopped if is_fitted else state_if_running)
            )
            self.add_folder_button.config(state=state_if_running)
            for filename in self.target_widgets:
                for widget in self.target_widgets[filename].winfo_children():
                    widget.config(state=state_if_running)

    def create_target_controls(self, parent):
        frame = tk.LabelFrame(
            parent,
            text="Targets & Rules",
            bg=CONTROL_PANEL_BG,
            fg=CONTROL_PANEL_FG,
            padx=10,
            pady=10,
        )
        frame.pack(fill=tk.X, padx=10)

        tk.Label(
            frame,
            text="Add target images and assign a priority tier to each.",
            bg=CONTROL_PANEL_BG,
            fg="white",
            wraplength=300,
            justify="left",
        ).pack(anchor="w")

        button_frame = tk.Frame(frame, bg=CONTROL_PANEL_BG)
        button_frame.pack(fill=tk.X, pady=(5, 0))

        self.add_folder_button = tk.Button(
            button_frame,
            text="Add Folder...",
            command=self.add_target_folder, # Note the new function name
            state=tk.DISABLED,
        )
        self.add_folder_button.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(5, 0))

        tk.Label(
            frame,
            text="Conditions are loaded from rules.txt",
            fg="cyan",
            bg=CONTROL_PANEL_BG,
        ).pack(pady=(5, 0))

        self.targets_frame = tk.Frame(frame, bg=CONTROL_PANEL_BG)
        self.targets_frame.pack(fill=tk.X, pady=5)

    def remove_target(self, filename):
        """Removes a target from the GUI and the config dictionary."""
        if filename in self.target_widgets:
            self.target_widgets[filename].destroy()
            del self.target_widgets[filename]
        if filename in self.targets_config:
            del self.targets_config[filename]
            self.log_message(f"Removed target '{filename}'.")

    def add_target_folder(self):
        """Opens a dialog to select a folder and processes all valid images within."""
        folderpath = filedialog.askdirectory(
            title="Select Target Folder",
            initialdir=os.path.join(IMAGE_DIR, "target"),
        )
        if not folderpath:
            return

        for filename in sorted(os.listdir(folderpath)):
            if filename.lower().endswith((".png", ".jpg", ".jpeg")):
                filepath = os.path.join(folderpath, filename)
                self._process_target_filepath(filepath)

    def _process_target_filepath(self, filepath):
        """
        Processes a single target image file, adding it to the config and GUI.
        Includes logic to auto-detect tier from the filename.
        """
        filename = os.path.basename(filepath)
        if filename in self.targets_config:
            self.log_message(f"Target '{filename}' already added.")
            return

        # --- Auto-detect Tier from Filename ---
        detected_tier = "B" # Default tier
        valid_tiers = ["SS", "S", "A", "B"]
        try:
            # e.g., "kitasan_SS.png" -> "kitasan_SS" -> ["kitasan", "SS"]
            parts = os.path.splitext(filename)[0].split('_')
            if len(parts) > 1:
                tier_candidate = parts[-1].upper()
                if tier_candidate in valid_tiers:
                    detected_tier = tier_candidate
        except Exception:
            pass # Ignore parsing errors and use the default

        self.targets_config[filename] = {
            "tier": detected_tier,
            "goal_count": 1,
            "found": 0,
            "filepath": filepath,
            "confidence": 0.70 # Add default confidence
        }

        frame = tk.Frame(self.targets_frame, bg=CONTROL_PANEL_BG)
        frame.pack(fill=tk.X, pady=2)

        label_text = (filename[:16] + "...") if len(filename) > 18 else filename
        tk.Label(frame, text=label_text, bg=CONTROL_PANEL_BG, fg="cyan", width=18, anchor="w").pack(side=tk.LEFT, padx=(0, 5))

        tk.Label(frame, text="Tier:", bg=CONTROL_PANEL_BG, fg="white").pack(side=tk.LEFT)
        tier_combobox = ttk.Combobox(frame, values=valid_tiers, width=3, state="readonly")
        tier_combobox.set(detected_tier) # Set to the auto-detected tier
        tier_combobox.bind("<<ComboboxSelected>>", lambda event, f=filename, c=tier_combobox: self.update_target_tier(f, c))
        tier_combobox.pack(side=tk.LEFT, padx=(0, 5))

        tk.Label(frame, text="Goal:", bg=CONTROL_PANEL_BG, fg="white").pack(side=tk.LEFT)
        count_spinbox = tk.Spinbox(frame, from_=1, to=99, width=3)
        count_spinbox.config(command=lambda f=filename, s=count_spinbox: self.update_target_count(f, s))
        count_spinbox.pack(side=tk.LEFT, padx=(0, 5))

        tk.Label(frame, text="Conf:", bg=CONTROL_PANEL_BG, fg="white").pack(side=tk.LEFT)
        conf_spinbox = tk.Spinbox(frame, from_=0.5, to=0.95, increment=0.05, width=4, format="%.2f")
        conf_spinbox.delete(0, "end")
        conf_spinbox.insert(0, "0.70")
        conf_spinbox.config(command=lambda f=filename, s=conf_spinbox: self.update_target_confidence(f, s))
        conf_spinbox.pack(side=tk.LEFT, padx=(0, 5))

        remove_btn = tk.Button(frame, text="✕", command=lambda f=filename: self.remove_target(f), fg="red", bg=CONTROL_PANEL_BG, relief="flat", font=("", 10))
        remove_btn.pack(side=tk.LEFT)

        self.target_widgets[filename] = frame

    def update_target_tier(self, filename, combobox):
        """Updates the tier for a target card."""
        try:
            selected_tier = combobox.get()
            self.targets_config[filename]["tier"] = selected_tier
            self.log_message(f"Set tier for '{filename}' to {selected_tier}.")
        except KeyError:
            pass

    def update_target_count(self, filename, spinbox):
        """Updates the goal count for a target card."""
        try:
            self.targets_config[filename]["goal_count"] = int(spinbox.get())
            self.log_message(f"Set goal count for '{filename}' to {spinbox.get()}.")
        except (ValueError, KeyError):
            pass

    def update_target_confidence(self, filename, spinbox):
        """Updates the template-matching confidence threshold for a target card."""
        try:
            confidence = float(spinbox.get())
            self.targets_config[filename]["confidence"] = confidence
            self.log_message(
                f"Set confidence for '{filename}' to {confidence:.2f}."
            )
        except (ValueError, KeyError):
            pass

    def log_message(self, msg):
        self.log_queue.put(f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}")

    def display_log_message(self, msg):
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, msg + "\n")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)


if __name__ == "__main__":
    # Make sure to have an 'images' folder in the same directory as this script.
    if not os.path.exists("images"):
        os.makedirs("images")
        print(
            "Created 'images' directory. Please place your target PNG files inside it."
        )

    root = tk.Tk()
    app = App(root)
    root.mainloop()
