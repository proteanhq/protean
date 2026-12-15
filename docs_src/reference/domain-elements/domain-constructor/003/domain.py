from protean import Domain

# --8<-- [start:environment]
# Using environment variable
# export DOMAIN_ROOT_PATH="/path/to/domain"
domain = Domain()  # Will use DOMAIN_ROOT_PATH
# --8<-- [end:environment]

domain.init()
