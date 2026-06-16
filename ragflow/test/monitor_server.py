#!/usr/bin/env python3
"""
Server resource monitoring script for RAGFlow testing.

Continuously monitors CPU, Memory, and GPU usage while tests are running.
Outputs metrics to a JSONL file (one JSON object per line).

Usage:
    python monitor_server.py [--interval SECONDS] [--output FILE]
"""

import argparse
import json
import time
import sys
from datetime import datetime
from pathlib import Path

try:
    import psutil
except ImportError:
    print("Error: psutil not installed. Run: pip install psutil", file=sys.stderr)
    sys.exit(1)

try:
    import GPUtil
except ImportError:
    GPUtil = None
    print("Warning: GPUtil not installed. GPU metrics disabled. Run: pip install gputil", file=sys.stderr)


def get_system_metrics():
    """Collect system-wide CPU, Memory, and GPU metrics."""
    timestamp = datetime.now().isoformat()
    
    # CPU metrics
    cpu_percent = psutil.cpu_percent(interval=0.1, percpu=False)
    cpu_per_core = psutil.cpu_percent(interval=0.1, percpu=True)
    
    # Memory metrics
    mem = psutil.virtual_memory()
    
    # GPU metrics (if available)
    gpu_metrics = []
    if GPUtil:
        try:
            gpus = GPUtil.getGPUs()
            for g in gpus:
                gpu_metrics.append({
                    "id": g.id,
                    "name": g.name,
                    "load_percent": round(g.load * 100, 2),
                    "memory_used_mb": round(g.memoryUsed, 2),
                    "memory_total_mb": round(g.memoryTotal, 2),
                    "memory_percent": round((g.memoryUsed / g.memoryTotal) * 100, 2) if g.memoryTotal > 0 else 0,
                    "temperature_c": g.temperature,
                })
        except Exception as e:
            gpu_metrics = [{"error": str(e)}]
    
    # Disk I/O (optional - can be expensive)
    # disk_io = psutil.disk_io_counters()
    
    metrics = {
        "timestamp": timestamp,
        "cpu": {
            "percent_total": round(cpu_percent, 2),
            "percent_per_core": [round(x, 2) for x in cpu_per_core],
            "count": psutil.cpu_count(),
        },
        "memory": {
            "percent": round(mem.percent, 2),
            "used_mb": round(mem.used / 1024 / 1024, 2),
            "available_mb": round(mem.available / 1024 / 1024, 2),
            "total_mb": round(mem.total / 1024 / 1024, 2),
        },
        "gpus": gpu_metrics,
    }
    
    return metrics


def monitor_continuous(interval=1.0, output_file="server_metrics.jsonl", verbose=False):
    """
    Continuously monitor and log system metrics.
    
    Args:
        interval: Seconds between measurements
        output_file: Path to output JSONL file
        verbose: Print metrics to stdout as well
    """
    output_path = Path(output_file)
    
    print(f"[Monitor] Starting continuous monitoring (interval={interval}s)", file=sys.stderr)
    print(f"[Monitor] Output: {output_path.absolute()}", file=sys.stderr)
    print(f"[Monitor] Press Ctrl+C to stop", file=sys.stderr)
    
    try:
        with open(output_path, 'w') as f:
            iteration = 0
            while True:
                try:
                    metrics = get_system_metrics()
                    
                    # Write to file
                    f.write(json.dumps(metrics) + '\n')
                    f.flush()
                    
                    # Optional verbose output
                    if verbose:
                        gpu_summary = ", ".join([
                            f"GPU{g['id']}:{g['load_percent']:.0f}%/{g['memory_percent']:.0f}%" 
                            for g in metrics['gpus'] if 'id' in g
                        ]) if metrics['gpus'] else "No GPU"
                        
                        print(
                            f"[{iteration:05d}] CPU:{metrics['cpu']['percent_total']:5.1f}% "
                            f"MEM:{metrics['memory']['percent']:5.1f}% "
                            f"{gpu_summary}",
                            file=sys.stderr
                        )
                    
                    iteration += 1
                    time.sleep(interval)
                    
                except KeyboardInterrupt:
                    raise
                except Exception as e:
                    print(f"[Monitor] Error collecting metrics: {e}", file=sys.stderr)
                    time.sleep(interval)
                    
    except KeyboardInterrupt:
        print(f"\n[Monitor] Stopped. Collected {iteration} samples.", file=sys.stderr)
    except Exception as e:
        print(f"[Monitor] Fatal error: {e}", file=sys.stderr)
        sys.exit(1)


def main():
    parser = argparse.ArgumentParser(description="Monitor server resources during testing")
    parser.add_argument(
        '--interval',
        type=float,
        default=1.0,
        help='Seconds between measurements (default: 1.0)'
    )
    parser.add_argument(
        '--output',
        type=str,
        default='server_metrics.jsonl',
        help='Output file path (default: server_metrics.jsonl)'
    )
    parser.add_argument(
        '--verbose',
        action='store_true',
        help='Print metrics to stderr as well'
    )
    
    args = parser.parse_args()
    
    monitor_continuous(
        interval=args.interval,
        output_file=args.output,
        verbose=args.verbose
    )


if __name__ == "__main__":
    main()



