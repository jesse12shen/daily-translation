package dev.dailytranslation.auth.config;

import java.time.Duration;

import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.source.ImmutableJWKSet;
import com.nimbusds.jose.jwk.source.JWKSource;
import com.nimbusds.jose.proc.SecurityContext;
import dev.dailytranslation.auth.account.AccountRepository;
import dev.dailytranslation.auth.ott.LoggingMagicLinkSender;
import dev.dailytranslation.auth.ott.MagicLinkSender;
import dev.dailytranslation.auth.ott.SendMagicLinkHandler;

import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.annotation.Order;
import org.springframework.http.MediaType;
import org.springframework.jdbc.core.JdbcOperations;
import org.springframework.security.authentication.ott.GenerateOneTimeTokenRequest;
import org.springframework.security.authentication.ott.JdbcOneTimeTokenService;
import org.springframework.security.authentication.ott.OneTimeTokenService;
import org.springframework.security.config.Customizer;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.config.annotation.web.configuration.EnableWebSecurity;
import org.springframework.security.crypto.factory.PasswordEncoderFactories;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.security.oauth2.core.oidc.endpoint.OidcParameterNames;
import org.springframework.security.oauth2.server.authorization.OAuth2TokenType;
import org.springframework.security.oauth2.server.authorization.token.JwtEncodingContext;
import org.springframework.security.oauth2.server.authorization.token.OAuth2TokenCustomizer;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.LoginUrlAuthenticationEntryPoint;
import org.springframework.security.web.authentication.SimpleUrlAuthenticationFailureHandler;
import org.springframework.security.web.util.matcher.MediaTypeRequestMatcher;
import org.springframework.security.web.webauthn.management.JdbcPublicKeyCredentialUserEntityRepository;
import org.springframework.security.web.webauthn.management.JdbcUserCredentialRepository;
import org.springframework.security.web.webauthn.management.PublicKeyCredentialUserEntityRepository;
import org.springframework.security.web.webauthn.management.UserCredentialRepository;

/**
 * Two filter chains:
 * <ol>
 *   <li>the OAuth 2.1 / OpenID Connect endpoints (/oauth2/*, /.well-known/*, /userinfo, /connect/logout), and</li>
 *   <li>everything a person sees: sign-in (password, emailed link, passkey), registration and the account page.</li>
 * </ol>
 * Client apps never see a password. They send people to /oauth2/authorize, and get back a signed ID token.
 */
@Configuration
@EnableWebSecurity
public class SecurityConfig {

    @Bean
    @Order(1)
    SecurityFilterChain authorizationServerChain(HttpSecurity http) throws Exception {
        http
            .oauth2AuthorizationServer(as -> {
                http.securityMatcher(as.getEndpointsMatcher());
                as.oidc(Customizer.withDefaults()); // discovery, userinfo, RP-initiated logout
            })
            .authorizeHttpRequests(auth -> auth.anyRequest().authenticated())
            // Not signed in yet? Browsers go to the login page; API callers get a 401.
            .exceptionHandling(ex -> ex.defaultAuthenticationEntryPointFor(
                    new LoginUrlAuthenticationEntryPoint("/login"),
                    new MediaTypeRequestMatcher(MediaType.TEXT_HTML)))
            .oauth2ResourceServer(rs -> rs.jwt(Customizer.withDefaults())); // for /userinfo
        return http.build();
    }

    @Bean
    @Order(2)
    SecurityFilterChain appChain(HttpSecurity http, AuthProperties props, SendMagicLinkHandler magicLinkHandler)
            throws Exception {
        Duration linkTtl = props.magicLinkTtl();
        http
            .authorizeHttpRequests(auth -> auth
                .requestMatchers("/login", "/register", "/ott/sent", "/error", "/css/**", "/favicon.ico").permitAll()
                .anyRequest().authenticated())
            .formLogin(form -> form.loginPage("/login").permitAll())
            .oneTimeTokenLogin(ott -> ott
                .loginPage("/login")
                .loginProcessingUrl("/login/ott") // set explicitly: loginPage() would otherwise move it to /login
                .generateRequestResolver(request -> {
                    String email = request.getParameter("username");
                    return email == null ? null
                            : new GenerateOneTimeTokenRequest(AccountRepository.normalize(email), linkTtl);
                })
                .authenticationFailureHandler(new SimpleUrlAuthenticationFailureHandler("/login?error"))
                .tokenGenerationSuccessHandler(magicLinkHandler))
            .webAuthn(passkeys -> passkeys
                .rpId(props.passkeys().rpId())
                .rpName(props.passkeys().rpName())
                .allowedOrigins(props.passkeys().allowedOrigins()))
            .logout(logout -> logout.logoutSuccessUrl("/login?logout"));
        return http.build();
    }

    /** Puts the account's stable id in "sub" (not the email, which can change) and adds the email claim. */
    @Bean
    OAuth2TokenCustomizer<JwtEncodingContext> tokenCustomizer(AccountRepository accounts) {
        return context -> {
            boolean idToken = OidcParameterNames.ID_TOKEN.equals(context.getTokenType().getValue());
            boolean accessToken = OAuth2TokenType.ACCESS_TOKEN.equals(context.getTokenType());
            if (!idToken && !accessToken) return;
            accounts.findByEmail(context.getPrincipal().getName()).ifPresent(account -> {
                context.getClaims().subject(account.id().toString());
                if (idToken && context.getAuthorizedScopes().contains("email")) {
                    context.getClaims().claim("email", account.email());
                    // No inbox check yet, so don't claim the address is verified.
                    context.getClaims().claim("email_verified", false);
                }
            });
        };
    }

    @Bean
    JWKSource<SecurityContext> jwkSource(AuthProperties props) {
        JWKSet keys = SigningKeys.loadOrCreate(props.jwkFile());
        return new ImmutableJWKSet<>(keys);
    }

    /** bcrypt today, with an "{id}" prefix so the hashing scheme can change later without a reset. */
    @Bean
    PasswordEncoder passwordEncoder() {
        return PasswordEncoderFactories.createDelegatingPasswordEncoder();
    }

    @Bean
    OneTimeTokenService oneTimeTokenService(JdbcOperations jdbc) {
        return new JdbcOneTimeTokenService(jdbc);
    }

    @Bean
    PublicKeyCredentialUserEntityRepository passkeyUsers(JdbcOperations jdbc) {
        return new JdbcPublicKeyCredentialUserEntityRepository(jdbc);
    }

    @Bean
    UserCredentialRepository passkeyCredentials(JdbcOperations jdbc) {
        return new JdbcUserCredentialRepository(jdbc);
    }

    /** Logs sign-in links. Define your own MagicLinkSender bean (e.g. with spring-boot-starter-mail) to email them. */
    @Bean
    @ConditionalOnMissingBean(MagicLinkSender.class)
    MagicLinkSender magicLinkSender() {
        return new LoggingMagicLinkSender();
    }
}
