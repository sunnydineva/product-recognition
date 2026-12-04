package org.sunnydineva.inventory.common.exception;

import org.junit.jupiter.api.Test;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ProblemDetail;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.web.context.request.ServletWebRequest;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertTrue;

class GlobalExceptionHandlerTest {

    private final GlobalExceptionHandler handler = new GlobalExceptionHandler();

    @Test
    void browserNavigationGetsTheStyledHtmlPageWithNotFoundStatus() {
        var response = handler.handleMissingResource(
                null, request("GET", "/api/inventory/ui/missing-page", MediaType.TEXT_HTML_VALUE));

        assertEquals(404, response.getStatusCode().value());
        assertEquals(MediaType.TEXT_HTML, response.getHeaders().getContentType());
        String html = (String) response.getBody();
        assertTrue(html.contains("lang=\"bg\""));
        assertTrue(html.contains("aria-label=\"Навигация\""));
        assertTrue(html.contains("site-footer"));
        assertTrue(html.contains("Към началната страница"));
    }

    @Test
    void apiMissRemainsProblemJsonEvenWhenHtmlIsAccepted() {
        var response = handler.handleMissingResource(
                null, request("GET", "/api/inventory/v1/missing", MediaType.TEXT_HTML_VALUE));

        assertEquals(404, response.getStatusCode().value());
        assertEquals(MediaType.APPLICATION_PROBLEM_JSON, response.getHeaders().getContentType());
        assertInstanceOf(ProblemDetail.class, response.getBody());
    }

    @Test
    void nonNavigationRequestDoesNotReceiveTheHtmlPage() {
        var response = handler.handleMissingResource(null, request("POST", "/unknown-page", MediaType.TEXT_HTML_VALUE));

        assertEquals(404, response.getStatusCode().value());
        assertEquals(MediaType.APPLICATION_PROBLEM_JSON, response.getHeaders().getContentType());
        assertInstanceOf(ProblemDetail.class, response.getBody());
    }

    private ServletWebRequest request(String method, String path, String accept) {
        MockHttpServletRequest request = new MockHttpServletRequest();
        request.setMethod(method);
        request.setRequestURI(path);
        request.addHeader(HttpHeaders.ACCEPT, accept);
        return new ServletWebRequest(request);
    }
}
