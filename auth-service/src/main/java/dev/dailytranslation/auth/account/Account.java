package dev.dailytranslation.auth.account;

import java.time.Instant;
import java.util.UUID;

/**
 * A person who can sign in. {@code id} is what client apps see as the token's "sub",
 * so it never changes even if the email does.
 */
public record Account(UUID id, String email, String passwordHash, boolean enabled, Instant createdAt) {
}
