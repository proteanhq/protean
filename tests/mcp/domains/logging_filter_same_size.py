import logging

# A flush makes the write reach the descriptor at import.
print("FILTER_IMPORT_2859", flush=True)


class Tag(logging.Filter):
    def filter(self, record):
        record.msg = f"TAG_B {record.msg}"
        return True
