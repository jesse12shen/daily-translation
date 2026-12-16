package dev.dailytranslation.auth.account;

import java.sql.Timestamp;
import java.time.Instant;
import java.util.Locale;
import java.util.Optional;
import java.util.UUID;

import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

@Repository
public class AccountRepository {

    private final JdbcClient jdbc;

    public AccountRepository(JdbcClient jdbc) {
        this.jdbc = jdbc;
    }

    /** Emails are matched case-insensitively and without surrounding spaces. */
    public static String normalize(String email) {
        return email == null ? "" : email.trim().toLowerCase(Locale.ROOT);
    }

    public Optional<Account> findByEmail(String email) {
        return jdbc.sql("select id, email, password_hash, enabled, created_at from accounts where email = ?")
                .param(normalize(email))
                .query((rs, n) -> new Account(
                        rs.getObject("id", UUID.class),
                        rs.getString("email"),
                        rs.getString("password_hash"),
                        rs.getBoolean("enabled"),
                        rs.getTimestamp("created_at").toInstant()))
                .optional();
    }

    /** @throws EmailTakenException if an account already uses this email */
    public Account create(String email, String passwordHash) {
        Account account = new Account(UUID.randomUUID(), normalize(email), passwordHash, true, Instant.now());
        try {
            jdbc.sql("insert into accounts (id, email, password_hash, enabled, created_at) values (?, ?, ?, ?, ?)")
                    .params(account.id(), account.email(), account.passwordHash(), account.enabled(),
                            Timestamp.from(account.createdAt()))
                    .update();
        } catch (DuplicateKeyException e) {
            throw new EmailTakenException();
        }
        return account;
    }

    public static class EmailTakenException extends RuntimeException {
        public EmailTakenException() {
            super("An account with that email already exists");
        }
    }
}
