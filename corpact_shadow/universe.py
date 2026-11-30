"""The same equity universe rule as ITKD; no database discovery."""
import re
EXCLUDED = {'debenture','debentures','debunture','debuntures','deventure','deventures','mutual fund','mutual funds'}

def symbol(value):
    if isinstance(value,bytes): value=value.decode('utf-8')
    if not isinstance(value,str): raise ValueError('Invalid symbol')
    value=value.strip().upper()
    if len(value)>32 or not re.fullmatch(r'[A-Z0-9][A-Z0-9./_-]*',value): raise ValueError(f'Invalid symbol {value!r}')
    return value

def sector_symbols(data,cap=1000):
    if not isinstance(data,(list,tuple)): raise ValueError('Expected list of sector records')
    found=set()
    for record in data:
        if not isinstance(record,dict): raise ValueError('Invalid sector record')
        desc=record.get('sector_description'); syms=record.get('symbols')
        if not isinstance(desc,str) or not desc.strip() or not isinstance(syms,(list,tuple,set)): raise ValueError('Invalid sector description or symbols list')
        desc=re.sub(r'\s+',' ',desc.strip().casefold().replace('_',' ').replace('-',' '))
        if desc not in EXCLUDED: found.update(symbol(s) for s in syms)
    if not found or len(found)>cap: raise ValueError('Empty or oversized eligible equity universe')
    return sorted(found)

def discover(cap):
    from utils.symbol_sector import SECTOR_SYMBOL_DATA
    return sector_symbols(SECTOR_SYMBOL_DATA,cap)
