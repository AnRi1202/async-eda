"""async_eda: 同期 RTL から束データ方式の非同期ネットリストと SDC を作るツール（開発中）。"""

from .netlist import FlipFlop, Netlist, load_json, synth_to_json

__all__ = ["FlipFlop", "Netlist", "load_json", "synth_to_json"]
__version__ = "0.0.1"
