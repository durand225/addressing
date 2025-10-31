"""
Device Collector CLI (Safe, Lab-only)

A simple command-line Python tool to manage simulated device lists (JSON), store in SQLite, list/search, export CSV, and detect new/removed devices.

Features:
- init: create SQLite DB
- import: import devices from JSON
- list: list devices (optional filter)
- export: export devices to CSV
- detect: compare DB to JSON snapshot

Dependencies:
- Python 3.10+
- click
- tabulate

Install dependencies:
```
python -m pip install click tabulate
```

Usage examples:
```
# Initialize DB
python device_collector_cli.py init

# Import JSON file
python device_collector_cli.py import devices.json

# List all devices
python device_collector_cli.py list

# List devices filtered by keyword
python device_collector_cli.py list --filter "vm-client"

# Export to CSV
python device_collector_cli.py export devices.csv

# Detect changes against snapshot
python device_collector_cli.py detect new_snapshot.json
```

Ethics reminder:
Only use this tool with devices/networks you own or have permission to test.
"""

import json
import sqlite3
import os
import csv
from datetime import datetime
import click
from tabulate import tabulate

DB_FILE = 'devices_cli.db'

# ---------- Database helpers ----------

def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS devices (
            device_id TEXT PRIMARY KEY,
            ip TEXT,
            hostname TEXT,
            vendor TEXT,
            interface TEXT,
            last_seen TEXT,
            source TEXT,
            tags TEXT,
            notes TEXT
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS imports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            imported_at TEXT
        )
    ''')
    conn.commit()
    conn.close()


def upsert_device(d):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''
        INSERT INTO devices(device_id, ip, hostname, vendor, interface, last_seen, source, tags, notes)
        VALUES(?,?,?,?,?,?,?,?,?)
        ON CONFLICT(device_id) DO UPDATE SET
          ip=excluded.ip,
          hostname=excluded.hostname,
          vendor=excluded.vendor,
          interface=excluded.interface,
          last_seen=excluded.last_seen,
          source=excluded.source,
          tags=excluded.tags,
          notes=excluded.notes
    ''', (
        d.get('device_id'), d.get('ip'), d.get('hostname'), d.get('vendor'),
        d.get('interface'), d.get('last_seen'), d.get('source'), d.get('tags'), d.get('notes')
    ))
    conn.commit()
    conn.close()


def list_devices(filter_term=None):
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    if filter_term:
        pattern = f'%{filter_term}%'
        c.execute('''
            SELECT device_id, ip, hostname, vendor, interface, last_seen, source, tags, notes
            FROM devices WHERE device_id LIKE ? OR ip LIKE ? OR hostname LIKE ? OR vendor LIKE ? OR tags LIKE ?
            ORDER BY last_seen DESC
        ''', (pattern, pattern, pattern, pattern, pattern))
    else:
        c.execute('''
            SELECT device_id, ip, hostname, vendor, interface, last_seen, source, tags, notes
            FROM devices ORDER BY last_seen DESC
        ''')
    rows = c.fetchall()
    conn.close()
    keys = ['device_id','ip','hostname','vendor','interface','last_seen','source','tags','notes']
    return [dict(zip(keys, r)) for r in rows]

# ---------- File helpers ----------

def load_json_file(path):
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, 'r') as f:
        return json.load(f)


def export_to_csv(devices, outfile):
    with open(outfile, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['device_id','ip','hostname','vendor','interface','last_seen','source','tags','notes'])
        for d in devices:
            writer.writerow([d.get(k, '') for k in ['device_id','ip','hostname','vendor','interface','last_seen','source','tags','notes']])

# ---------- CLI ----------
@click.group()
def cli():
    pass

@cli.command()
def init():
    """Initialize the SQLite database"""
    init_db()
    click.echo(f"Initialized database: {DB_FILE}")

@cli.command(name='import')
@click.argument('json_file', type=click.Path(exists=True))
def import_cmd(json_file):
    """Import devices from JSON file"""
    entries = load_json_file(json_file)
    if not isinstance(entries, list):
        click.echo('JSON must be an array of devices')
        return

    init_db()
    imported = 0
    new = 0
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    for d in entries:
        if 'device_id' not in d:
            continue
        c.execute('SELECT 1 FROM devices WHERE device_id=?', (d['device_id'],))
        exists = c.fetchone() is not None
        upsert_device(d)
        imported += 1
        if not exists:
            new += 1
    c.execute('INSERT INTO imports(imported_at) VALUES(?)', (datetime.utcnow().isoformat(),))
    conn.commit()
    conn.close()

    click.echo(f"Imported {imported} entries ({new} new) into {DB_FILE}")

@cli.command()
@click.option('--filter', '-f', 'filter_term', default=None, help='Filter term')
def list(filter_term):
    """List devices"""
    init_db()
    devices = list_devices(filter_term)
    if not devices:
        click.echo('No devices found.')
        return
    table = [[d['device_id'], d['ip'], d['hostname'], d['vendor'], d['last_seen'], d['source'], d['tags']] for d in devices]
    headers = ['Device ID','IP','Hostname','Vendor','Last seen','Source','Tags']
    click.echo(tabulate(table, headers=headers))

@cli.command()
@click.argument('outfile', type=click.Path())
def export(outfile):
    """Export devices to CSV"""
    init_db()
    devices = list_devices()
    export_to_csv(devices, outfile)
    click.echo(f"Exported {len(devices)} devices to {outfile}")

@cli.command()
@click.argument('snapshot_file', type=click.Path(exists=True))
def detect(snapshot_file):
    """Detect changes vs JSON snapshot"""
    init_db()
    entries = load_json_file(snapshot_file)
    db_devices = list_devices()
    db_ids = {d['device_id'] for d in db_devices}
    file_ids = {d['device_id'] for d in entries if 'device_id' in d}

    added = file_ids - db_ids
    removed = db_ids - file_ids

    if not added and not removed:
        click.echo('No differences detected.')
        return

    if added:
        click.echo('\nAdded in snapshot:')
        for d in entries:
            if d.get('device_id') in added:
                click.echo(f"{d.get('device_id')} - {d.get('hostname','')} - {d.get('ip','')}")

    if removed:
        click.echo('\nRemoved from snapshot:')
        for d in db_devices:
            if d.get('device_id') in removed:
                click.echo(f"{d.get('device_id')} - {d.get('hostname','')} - {d.get('ip','')}")

if __name__ == '__main__':
    cli()
