package dev.dailytranslation.auth.ott;

/** Delivers a one-time sign-in link. Swap the logging version for a real mailer before going public. */
public interface MagicLinkSender {

    void send(String email, String link);
}
