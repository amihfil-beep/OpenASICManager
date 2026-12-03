"""Read-only ASIC lookup and active-job diagnostics by exact IP address.

This helper never controls miners or Tuya devices and never updates the DB.
Output deliberately excludes credentials and other sensitive miner fields.
"""
import ipaddress
import sqlite3


class MinerMappingError(RuntimeError):
    """The miner-to-IP mapping cannot be safely established."""


def inspect_miner_by_ip(database_path, ip_address):
    try:
        if str(ipaddress.IPv4Address(ip_address)) != ip_address:
            raise MinerMappingError("Invalid canonical IPv4 address")
    except (ipaddress.AddressValueError, TypeError):
        raise MinerMappingError("Invalid canonical IPv4 address") from None
    if type(database_path) is not str or not database_path.startswith("/"):
        raise MinerMappingError("Absolute database path is required")
    # No SQLite migrations, WAL setup or other DB writes are permitted here.
    connection = None
    try:
        connection = sqlite3.connect(
            "file:" + database_path + "?mode=ro", uri=True, timeout=3,
        )
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT id, name, ip, enabled, last_state, last_seen "
            "FROM miners WHERE ip=?", (ip_address,),
        ).fetchall()
        if len(rows) != 1:
            raise MinerMappingError("Miner IP does not resolve uniquely")
        row = rows[0]
        jobs = connection.execute(
            "SELECT id, status, action FROM control_jobs "
            "WHERE miner_id=? AND status IN ('QUEUED','RUNNING') "
            "ORDER BY id", (row["id"],),
        ).fetchall()
        return {
            "miner_id": row["id"],
            "name": row["name"],
            "ip": row["ip"],
            "enabled": bool(row["enabled"]),
            "last_state": row["last_state"],
            "last_seen": row["last_seen"],
            "active_job_ids": [job["id"] for job in jobs],
            "active_job_count": len(jobs),
            # Report only, never grants power dispatch.
            "safe_to_switch": False,
        }
    except MinerMappingError:
        raise
    except (sqlite3.Error, ValueError):
        raise MinerMappingError("Read-only miner lookup unavailable") from None
    finally:
        if connection is not None:
            connection.close()


__all__ = ("MinerMappingError", "inspect_miner_by_ip")
