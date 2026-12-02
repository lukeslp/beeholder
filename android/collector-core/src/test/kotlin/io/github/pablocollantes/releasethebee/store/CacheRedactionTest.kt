package io.github.pablocollantes.releasethebee.store
import org.junit.Test
import org.junit.Assert.*
class CacheRedactionTest {
    @Test fun `deletion also removes hidden migration copies and pending text`() {
        val old="""{"entries":[{"id":"a","title":"remove sentinel"},{"id":"b","title":"keep sentinel"}],"pending":{"a":{"text":"remove sentinel"},"b":{"done":false}}}"""
        val redacted=CacheRedaction.remove(old,listOf("a"))
        assertFalse(redacted.contains("remove sentinel"));assertTrue(redacted.contains("keep sentinel"))
    }
}
