package com.ai3dcompanion.acceptance.config

import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test

class AcceptanceConfigStoreTest {
    @Test
    fun httpsAcceptsDnsStrictIpv4AndIpv6HostsForAllBuilds() {
        val accepted = listOf(
            "https://backend.example.com/api",
            "https://127.0.0.1",
            "https://8.8.8.8:443/api",
            "https://[2001:db8::1]/api",
        )

        accepted.forEach { value ->
            assertEquals(value, AcceptanceConfigStore.normalizeBaseUrl("$value/", isDebugBuild = false))
        }
    }

    @Test
    fun httpsRejectsAmbiguousNumericHosts() {
        listOf(
            "https://010.0.0.1",
            "https://127.1",
            "https://2130706433",
            "https://999.1.1.1",
            "https://1.2.3",
            "https://1..2.3",
        ).forEach { value -> assertInvalid(value, isDebugBuild = false) }
    }

    @Test
    fun debugAcceptsOnlyNumericPrivateAndLoopbackCleartextHosts() {
        val accepted = listOf(
            "http://10.0.2.2:8787",
            "http://10.12.34.56",
            "http://172.16.0.1",
            "http://172.31.255.254",
            "http://192.168.1.2",
            "http://127.0.0.1",
            "http://localhost",
            "http://[::1]:8787",
        )

        accepted.forEach { value ->
            assertEquals(value, AcceptanceConfigStore.normalizeBaseUrl(value, isDebugBuild = true))
        }
    }

    @Test
    fun publicOrAmbiguousCleartextHostsAreRejectedWithoutDnsResolution() {
        listOf(
            "http://example.com",
            "http://8.8.8.8",
            "http://172.32.0.1",
            "http://10.0.0.1.example",
            "http://127.1",
            "http://010.0.0.1",
        ).forEach { value -> assertInvalid(value, isDebugBuild = true) }

        assertInvalid("http://127.0.0.1", isDebugBuild = false)
    }

    @Test
    fun ambiguousOrCredentialBearingBaseUrlsAreRejected() {
        listOf(
            "https://user:secret@example.com",
            "https://example.com/api?token=secret",
            "https://example.com/api#fragment",
            "https:///missing-host",
            "https://example.com:70000",
        ).forEach { value -> assertInvalid(value, isDebugBuild = true) }
    }

    private fun assertInvalid(value: String, isDebugBuild: Boolean) {
        try {
            AcceptanceConfigStore.normalizeBaseUrl(value, isDebugBuild)
            fail("Expected invalid base URL: $value")
        } catch (exception: IllegalArgumentException) {
            assertEquals("acceptance_base_url_invalid", exception.message)
        }
    }
}
