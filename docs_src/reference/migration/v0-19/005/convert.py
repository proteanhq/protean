# --8<-- [start:convert]
import json
import pickle
import sqlite3


def convert_depots(connection: sqlite3.Connection) -> None:
    rows = connection.execute(
        "SELECT id, depots FROM \"order\" WHERE typeof(depots) = 'blob'"
    ).fetchall()
    for order_id, value in rows:
        connection.execute(
            'UPDATE "order" SET depots = ? WHERE id = ?',
            (json.dumps(pickle.loads(value), default=str), order_id),
        )
    connection.execute("UPDATE \"order\" SET depots = '[]' WHERE depots IS NULL")
    connection.commit()


# --8<-- [end:convert]
