package dev.dailytranslation.auth;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.csrf;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.httpBasic;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.model;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.redirectedUrl;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;

import dev.dailytranslation.auth.account.AccountRepository;
import dev.dailytranslation.auth.ott.MagicLinkSender;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Primary;
import org.springframework.mock.web.MockHttpSession;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;
import org.springframework.web.util.UriComponentsBuilder;

@SpringBootTest
@AutoConfigureMockMvc
@ActiveProfiles("test")
class SignInFlowTests {

    static final String CLIENT_ID = "daily-translation";
    static final String CLIENT_SECRET = "dev-client-secret";
    static final String REDIRECT_URI = "http://localhost:8000/auth/callback";

    @Autowired MockMvc mvc;
    @Autowired JwtDecoder jwtDecoder;
    @Autowired AccountRepository accounts;
    @Autowired CapturingSender sentLinks;

    final JsonMapper json = JsonMapper.builder().build();

    @TestConfiguration
    static class Config {
        @Bean
        @Primary
        CapturingSender capturingSender() {
            return new CapturingSender();
        }
    }

    static class CapturingSender implements MagicLinkSender {
        final List<String[]> sent = new CopyOnWriteArrayList<>();

        @Override
        public void send(String email, String link) {
            sent.add(new String[] {email, link});
        }
    }

    // ------------------------------------------------------------------ helpers

    private String newEmail() {
        return "player-" + UUID.randomUUID() + "@example.com";
    }

    private void register(String email, String password) throws Exception {
        mvc.perform(post("/register").with(csrf())
                        .param("email", email).param("password", password).param("confirmPassword", password))
                .andExpect(redirectedUrl("/login?registered"));
    }

    private static String s256(String verifier) throws Exception {
        byte[] digest = MessageDigest.getInstance("SHA-256").digest(verifier.getBytes(StandardCharsets.US_ASCII));
        return Base64.getUrlEncoder().withoutPadding().encodeToString(digest);
    }

    private static String authorizeUrl(String challenge, String state, String nonce) {
        return UriComponentsBuilder.fromPath("/oauth2/authorize")
                .queryParam("response_type", "code")
                .queryParam("client_id", CLIENT_ID)
                .queryParam("redirect_uri", REDIRECT_URI)
                .queryParam("scope", "openid profile email")
                .queryParam("state", state)
                .queryParam("nonce", nonce)
                .queryParam("code_challenge", challenge)
                .queryParam("code_challenge_method", "S256")
                .build().toUriString();
    }

    /** The browser side of the authorization code flow, starting from a session that's already signed in. */
    private String authorizationCode(MockHttpSession session, String challenge, String state, String nonce)
            throws Exception {
        MvcResult result = mvc.perform(get(authorizeUrl(challenge, state, nonce)).session(session))
                .andExpect(status().is3xxRedirection()).andReturn();
        String location = result.getResponse().getRedirectedUrl();
        assertThat(location).startsWith(REDIRECT_URI);
        Map<String, String> params = UriComponentsBuilder.fromUri(URI.create(location)).build().getQueryParams().toSingleValueMap();
        assertThat(params.get("state")).isEqualTo(state);
        return params.get("code");
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> exchange(String code, String verifier) throws Exception {
        MvcResult result = mvc.perform(post("/oauth2/token").with(httpBasic(CLIENT_ID, CLIENT_SECRET))
                        .param("grant_type", "authorization_code")
                        .param("code", code)
                        .param("redirect_uri", REDIRECT_URI)
                        .param("code_verifier", verifier))
                .andExpect(status().isOk()).andReturn();
        return json.readValue(result.getResponse().getContentAsString(), Map.class);
    }

    // ------------------------------------------------------------------ tests

    @Test
    void discoveryAdvertisesPkceAndLogout() throws Exception {
        mvc.perform(get("/.well-known/openid-configuration"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.issuer").value("http://localhost:9000"))
                .andExpect(jsonPath("$.code_challenge_methods_supported[0]").value("S256"))
                .andExpect(jsonPath("$.end_session_endpoint").value("http://localhost:9000/connect/logout"))
                .andExpect(jsonPath("$.jwks_uri").value("http://localhost:9000/oauth2/jwks"));
    }

    @Test
    void passwordSignInThroughAuthorizationCodeWithPkce() throws Exception {
        String email = newEmail();
        register(email, "correct horse battery");

        String verifier = "verifier-" + UUID.randomUUID() + UUID.randomUUID();
        String challenge = s256(verifier);
        MockHttpSession session = new MockHttpSession();

        // Not signed in yet: the browser is sent to the login page, and the request is saved.
        mvc.perform(get(authorizeUrl(challenge, "st-1", "n-1")).session(session).accept("text/html"))
                .andExpect(status().is3xxRedirection())
                .andExpect(redirectedUrl("/login"));

        // Sign in with the password; Spring sends the browser back to the saved authorize request.
        MvcResult login = mvc.perform(post("/login").with(csrf()).session(session)
                        .param("username", email.toUpperCase()).param("password", "correct horse battery"))
                .andExpect(status().is3xxRedirection()).andReturn();
        assertThat(login.getResponse().getRedirectedUrl()).contains("/oauth2/authorize");
        session = (MockHttpSession) login.getRequest().getSession();

        String code = authorizationCode(session, challenge, "st-1", "n-1");
        Map<String, Object> tokens = exchange(code, verifier);

        Jwt idToken = jwtDecoder.decode((String) tokens.get("id_token"));
        UUID accountId = accounts.findByEmail(email).orElseThrow().id();
        assertThat(idToken.getSubject()).isEqualTo(accountId.toString());
        assertThat(idToken.getIssuer().toString()).isEqualTo("http://localhost:9000");
        assertThat(idToken.getAudience()).containsExactly(CLIENT_ID);
        assertThat(idToken.getClaimAsString("nonce")).isEqualTo("n-1");
        assertThat(idToken.getClaimAsString("email")).isEqualTo(email);
        assertThat(idToken.getClaimAsBoolean("email_verified")).isFalse();
    }

    @Test
    void wrongCodeVerifierIsRejected() throws Exception {
        String email = newEmail();
        register(email, "correct horse battery");
        MockHttpSession session = (MockHttpSession) mvc.perform(post("/login").with(csrf())
                        .param("username", email).param("password", "correct horse battery"))
                .andReturn().getRequest().getSession();
        String code = authorizationCode(session, s256("the-real-verifier-0123456789-0123456789-abc"), "st", "n");

        mvc.perform(post("/oauth2/token").with(httpBasic(CLIENT_ID, CLIENT_SECRET))
                        .param("grant_type", "authorization_code").param("code", code)
                        .param("redirect_uri", REDIRECT_URI)
                        .param("code_verifier", "some-other-verifier-0123456789-0123456789-xyz"))
                .andExpect(status().isBadRequest())
                .andExpect(jsonPath("$.error").value("invalid_grant"));
    }

    @Test
    void authorizeWithoutPkceIsRefused() throws Exception {
        String email = newEmail();
        register(email, "correct horse battery");
        MockHttpSession session = (MockHttpSession) mvc.perform(post("/login").with(csrf())
                        .param("username", email).param("password", "correct horse battery"))
                .andReturn().getRequest().getSession();
        String noPkce = UriComponentsBuilder.fromPath("/oauth2/authorize")
                .queryParam("response_type", "code").queryParam("client_id", CLIENT_ID)
                .queryParam("redirect_uri", REDIRECT_URI).queryParam("scope", "openid")
                .queryParam("state", "s").build().toUriString();
        MvcResult result = mvc.perform(get(noPkce).session(session)).andExpect(status().is3xxRedirection()).andReturn();
        assertThat(result.getResponse().getRedirectedUrl()).contains("error=invalid_request");
    }

    @Test
    void wrongPasswordFails() throws Exception {
        String email = newEmail();
        register(email, "correct horse battery");
        mvc.perform(post("/login").with(csrf()).param("username", email).param("password", "nope nope nope"))
                .andExpect(redirectedUrl("/login?error"));
    }

    @Test
    void emailedLinkSignsIn() throws Exception {
        String email = newEmail();
        register(email, "correct horse battery");
        sentLinks.sent.clear();

        mvc.perform(post("/ott/generate").with(csrf()).param("username", " " + email.toUpperCase() + " "))
                .andExpect(redirectedUrl("/ott/sent"));
        assertThat(sentLinks.sent).hasSize(1);
        assertThat(sentLinks.sent.get(0)[0]).isEqualTo(email);
        String link = sentLinks.sent.get(0)[1];
        String token = UriComponentsBuilder.fromUri(URI.create(link)).build().getQueryParams().getFirst("token");
        assertThat(link).startsWith("http://localhost/login/ott?token=");

        // Opening the link shows a confirm page; it doesn't sign in by itself.
        mvc.perform(get("/login/ott").param("token", token)).andExpect(status().isOk());

        mvc.perform(post("/login/ott").with(csrf()).param("token", token))
                .andExpect(redirectedUrl("/"));
        // A token works once.
        mvc.perform(post("/login/ott").with(csrf()).param("token", token))
                .andExpect(redirectedUrl("/login?error"));
    }

    @Test
    void linkRequestForUnknownEmailLooksTheSameButSendsNothing() throws Exception {
        sentLinks.sent.clear();
        mvc.perform(post("/ott/generate").with(csrf()).param("username", newEmail()))
                .andExpect(redirectedUrl("/ott/sent"));
        assertThat(sentLinks.sent).isEmpty();
    }

    @Test
    void registrationChecksInput() throws Exception {
        String email = newEmail();
        register(email, "correct horse battery");

        mvc.perform(post("/register").with(csrf()).param("email", email.toUpperCase())
                        .param("password", "another long password").param("confirmPassword", "another long password"))
                .andExpect(status().isOk())
                .andExpect(model().attributeHasFieldErrorCode("form", "email", "taken"));

        mvc.perform(post("/register").with(csrf()).param("email", newEmail())
                        .param("password", "short").param("confirmPassword", "short"))
                .andExpect(model().attributeHasFieldErrorCode("form", "password", "short"));

        mvc.perform(post("/register").with(csrf()).param("email", newEmail())
                        .param("password", "long enough password").param("confirmPassword", "different password"))
                .andExpect(model().attributeHasFieldErrorCode("form", "confirmPassword", "mismatch"));

        mvc.perform(post("/register").with(csrf()).param("email", "not-an-email")
                        .param("password", "long enough password").param("confirmPassword", "long enough password"))
                .andExpect(model().attributeHasFieldErrors("form", "email"));
    }

    @Test
    void registrationNeedsCsrfToken() throws Exception {
        mvc.perform(post("/register").param("email", newEmail())
                        .param("password", "long enough password").param("confirmPassword", "long enough password"))
                .andExpect(status().isForbidden());
    }

    @Test
    void pagesRender() throws Exception {
        mvc.perform(get("/login")).andExpect(status().isOk());
        mvc.perform(get("/register")).andExpect(status().isOk());
        mvc.perform(get("/login/webauthn.js")).andExpect(status().isOk());
        mvc.perform(get("/")).andExpect(status().is3xxRedirection());
    }
}
