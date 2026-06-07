from enum import StrEnum


class SubjectScope(StrEnum):
    PLATFORM = "platform"
    TENANT = "tenant"
    ANONYMOUS = "anonymous"
    CONSUMER = "consumer"
