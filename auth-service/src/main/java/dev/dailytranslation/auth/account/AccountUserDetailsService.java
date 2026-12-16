package dev.dailytranslation.auth.account;

import org.springframework.security.core.userdetails.User;
import org.springframework.security.core.userdetails.UserDetails;
import org.springframework.security.core.userdetails.UserDetailsService;
import org.springframework.security.core.userdetails.UsernameNotFoundException;
import org.springframework.stereotype.Service;

/**
 * Used by every sign-in method (password, emailed link, passkey) to load the account.
 * The username is the email.
 */
@Service
public class AccountUserDetailsService implements UserDetailsService {

    private final AccountRepository accounts;

    public AccountUserDetailsService(AccountRepository accounts) {
        this.accounts = accounts;
    }

    @Override
    public UserDetails loadUserByUsername(String username) {
        Account account = accounts.findByEmail(username)
                .orElseThrow(() -> new UsernameNotFoundException("No such account"));
        return User.withUsername(account.email())
                // Accounts made without a password (future: link-only sign-up) can't use the password form.
                .password(account.passwordHash() == null ? "{noop}" + java.util.UUID.randomUUID() : account.passwordHash())
                .disabled(!account.enabled())
                .roles("USER")
                .build();
    }
}
