"""Resolve relative imports the same way ComfyUI loads a custom-node directory."""
import sys
from pathlib import Path
from types import ModuleType

package = ModuleType("qiniu_comfy")
package.__path__ = [str(Path(__file__).resolve().parents[1])]
sys.modules["qiniu_comfy"] = package
