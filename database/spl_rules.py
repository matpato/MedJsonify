###############################################################################
#                                                                             #
# @file: spl_rules.py                                                         #
# @description: Rules applied to DailyMed SPL records                         #
# @date: December 2026                                                        #
# @version: 1.0                                                               #
#                                                                             #
# Active ingredients: SPL class codes ACTIB (ingredient), ACTIM (active       #
# moiety) and ACTIR (reference drug); IACT (inactive) and CNTM                #
# (contaminant) are excluded. Used by the conversion, NER and the graph.      #
#                                                                             #
###############################################################################

ACTIVE_CLASS_CODES = {'ACTIB', 'ACTIM', 'ACTIR'}


def is_active(ingredient: dict) -> bool:
    """True if a JSON ingredient record ({'name','code','class_code'}) is active."""
    return (ingredient.get('class_code') or '').upper() in ACTIVE_CLASS_CODES
