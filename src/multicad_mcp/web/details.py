"""What the dashboard shows of a drawing, besides the drawing itself."""

import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)


def read_details(source: Any, previous_layers: List[dict]) -> Dict[str, Any]:
    """Return the counts, layers and blocks of a drawing. What fails is left empty.

    Args:
        source: Adapter to read from.
        previous_layers: The ones to keep if they cannot be read now.
    """
    try:
        entity_counts = source.get_entity_counts()
        total_entities = sum(entity_counts.values())
    except Exception as e:
        logger.warning(f"Could not get fast entity counts: {e}")
        entity_counts, total_entities = {}, 0
    try:
        layers = source.get_layers_info(entity_data=None)
    except Exception as e:
        logger.error(f"Failed to get layers info: {e}")
        layers = previous_layers
    return {
        "layers": layers,
        "blocks": _read_blocks(source),
        "entity_counts": entity_counts,
        "total_entities": total_entities,
    }


def _read_blocks(source: Any) -> List[dict]:
    try:
        counts = source.get_block_counts()
    except Exception as e:
        logger.warning(f"Could not count the blocks: {e}")
        counts = {}
    try:
        names = source.list_blocks()
    except Exception as e:
        logger.error(f"Failed to list blocks: {e}")
        return []
    blocks = []
    for name in names:
        info = {"Name": name, "ObjectCount": 0}
        try:
            info = source.get_block_info(name) or info
        except Exception as e:
            logger.warning(f"Could not read the block {name}: {e}")
        blocks.append({**info, "Count": counts.get(name, 0)})
    return blocks
