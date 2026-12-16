package dev.dailytranslation.auth.config;

import java.nio.file.Path;
import java.time.Duration;
import java.util.Set;

import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * Settings for this service that aren't covered by Spring Boot's own properties.
 *
 * @param jwkFile       where the token-signing key lives. Generated on first start if missing.
 *                      Keep it secret and back it up: rotating it signs everyone out of client apps.
 * @param passkeys      WebAuthn relying-party settings.
 * @param magicLinkTtl  how long a sign-in link stays valid.
 * @param minPasswordLength minimum password length at registration.
 */
@ConfigurationProperties("auth")
public record AuthProperties(Path jwkFile, Passkeys passkeys, Duration magicLinkTtl, int minPasswordLength) {

    public AuthProperties {
        if (jwkFile == null) jwkFile = Path.of("data/jwk.json");
        if (passkeys == null) passkeys = new Passkeys(null, null, null);
        if (magicLinkTtl == null) magicLinkTtl = Duration.ofMinutes(10);
        if (minPasswordLength <= 0) minPasswordLength = 12;
    }

    /**
     * @param rpId           the domain passkeys are bound to (no scheme or port), e.g. "localhost" or "auth.example.com"
     * @param rpName         the name shown by the browser's passkey prompt
     * @param allowedOrigins full origins this service is served from, e.g. "http://localhost:9000"
     */
    public record Passkeys(String rpId, String rpName, Set<String> allowedOrigins) {
        public Passkeys {
            if (rpId == null) rpId = "localhost";
            if (rpName == null) rpName = "Daily Translation";
            if (allowedOrigins == null || allowedOrigins.isEmpty()) allowedOrigins = Set.of("http://localhost:9000");
        }
    }
}
