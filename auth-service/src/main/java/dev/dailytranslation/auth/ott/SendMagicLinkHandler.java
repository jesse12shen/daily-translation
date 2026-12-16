package dev.dailytranslation.auth.ott;

import java.io.IOException;

import dev.dailytranslation.auth.account.AccountRepository;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;

import org.springframework.security.authentication.ott.OneTimeToken;
import org.springframework.security.web.authentication.ott.OneTimeTokenGenerationSuccessHandler;
import org.springframework.security.web.authentication.ott.RedirectOneTimeTokenGenerationSuccessHandler;
import org.springframework.stereotype.Component;
import org.springframework.web.servlet.support.ServletUriComponentsBuilder;

/**
 * Runs after Spring makes a one-time token. Sends the link only if the account exists, and always
 * shows the same "check your email" page, so the form can't be used to find out who has an account.
 */
@Component
public class SendMagicLinkHandler implements OneTimeTokenGenerationSuccessHandler {

    private final AccountRepository accounts;
    private final MagicLinkSender sender;
    private final OneTimeTokenGenerationSuccessHandler redirect = new RedirectOneTimeTokenGenerationSuccessHandler("/ott/sent");

    public SendMagicLinkHandler(AccountRepository accounts, MagicLinkSender sender) {
        this.accounts = accounts;
        this.sender = sender;
    }

    @Override
    public void handle(HttpServletRequest request, HttpServletResponse response, OneTimeToken token)
            throws IOException, jakarta.servlet.ServletException {
        if (accounts.findByEmail(token.getUsername()).isPresent()) {
            // Spring's default page at /login/ott shows the token and asks for a button press, so a mail
            // scanner that opens the link can't use up the token or sign anyone in.
            String link = ServletUriComponentsBuilder.fromContextPath(request)
                    .path("/login/ott")
                    .queryParam("token", token.getTokenValue())
                    .toUriString();
            sender.send(token.getUsername(), link);
        }
        redirect.handle(request, response, token);
    }
}
