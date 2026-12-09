"""Which fields can a release's code write? Read it from the Apex source.

    for (Quote q : quotes) {          q is a Quote
        q.Discount__c = MAX;          -> Quote.Discount__c
    }
    new Quote(Status = 'Draft')       -> Quote.Status

This is a pattern match, not a compiler. It finds direct assignments on
variables whose type it can see in the same file. It misses writes through
helper methods in other classes, dynamic sObject.put('Field__c', ...), and
Flows (a later step). Missing a write means a change goes unattributed; it
never means the wrong release gets blamed.
"""

import re
from pathlib import Path

STANDARD_SOBJECTS = {
    "Account", "Contact", "Lead", "Opportunity", "OpportunityLineItem", "Quote",
    "QuoteLineItem", "Contract", "Order", "OrderItem", "Product2", "PricebookEntry",
}

_COMMENTS = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
_STRINGS = re.compile(r"'(?:\\.|[^'\\])*'")
# "Quote q =", "Quote q;", "for (Quote q :", "(Quote q," and "(Quote q)" in signatures
_DECL = re.compile(r"\b([A-Z]\w*)\s+([a-zA-Z_]\w*)\s*(?=[=;:,)])")
_ASSIGN = re.compile(r"\b([a-zA-Z_]\w*)\.([A-Za-z_]\w*)\s*(?:[-+*/]?=)(?!=)")
_NEW = re.compile(r"\bnew\s+([A-Z]\w*)\s*\(([^()]*)\)")
_NAMED_ARG = re.compile(r"\b([A-Za-z_]\w*)\s*=(?!=)")


def apex_writes(source, sobjects=STANDARD_SOBJECTS):
    """Set of 'Object.Field' strings that this Apex source assigns."""
    code = _STRINGS.sub("''", _COMMENTS.sub("", source))
    types = {var: typ for typ, var in _DECL.findall(code) if typ in sobjects}
    writes = {f"{types[v]}.{f}" for v, f in _ASSIGN.findall(code) if v in types}
    for typ, args in _NEW.findall(code):
        if typ in sobjects:
            writes |= {f"{typ}.{f}" for f in _NAMED_ARG.findall(args)}
    return writes


def is_test(source):
    return "@istest" in source.lower()


def source_writes(paths, sobjects=None):
    """Union of writes across Apex classes and triggers; test classes are skipped."""
    sobjects = sobjects or STANDARD_SOBJECTS
    out = set()
    for p in map(Path, paths):
        if p.suffix not in (".cls", ".trigger"):
            continue
        text = p.read_text()
        if not is_test(text):
            out |= apex_writes(text, sobjects)
    return sorted(out)


def org_sobjects(source_root):
    """Standard objects plus every object folder under force-app."""
    found = {p.name for p in Path(source_root).glob("**/objects/*") if p.is_dir()}
    return STANDARD_SOBJECTS | found
