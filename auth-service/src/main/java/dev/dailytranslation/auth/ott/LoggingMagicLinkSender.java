package dev.dailytranslation.auth.ott;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Development only: writes the sign-in link to the log instead of emailing it. */
public class LoggingMagicLinkSender implements MagicLinkSender {

    private static final Logger log = LoggerFactory.getLogger(LoggingMagicLinkSender.class);

    @Override
    public void send(String email, String link) {
        log.info("Sign-in link for {}: {}", email, link);
    }
}
