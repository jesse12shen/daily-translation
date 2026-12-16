-- Accounts. "id" is the stable subject ("sub") client apps see in tokens.
create table accounts (
    id            uuid         not null primary key,
    email         varchar(255) not null unique,
    password_hash varchar(500),
    enabled       boolean      not null default true,
    created_at    timestamp with time zone not null default current_timestamp
);

-- Passkeys (Spring Security's WebAuthn JDBC schema, Postgres flavor).
create table user_entities (
    id           varchar(1000) not null primary key,
    name         varchar(255)  not null,
    display_name varchar(255)
);

create table user_credentials (
    credential_id                varchar(1000) not null primary key,
    user_entity_user_id          varchar(1000) not null,
    public_key                   bytea         not null,
    signature_count              bigint,
    uv_initialized               boolean,
    backup_eligible              boolean       not null,
    authenticator_transports     varchar(1000),
    public_key_credential_type   varchar(100),
    backup_state                 boolean       not null,
    attestation_object           bytea,
    attestation_client_data_json bytea,
    created                      timestamp,
    last_used                    timestamp,
    label                        varchar(1000) not null
);

-- One-time sign-in tokens (emailed links). Usernames are stored lowercased.
create table one_time_tokens (
    token_value varchar(36)  not null primary key,
    username    varchar(255) not null,
    expires_at  timestamp    not null
);
