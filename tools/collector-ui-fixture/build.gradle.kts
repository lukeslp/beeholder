import java.security.MessageDigest

plugins {
    id("com.android.application") version "8.7.3"
    id("org.jetbrains.kotlin.android") version "2.1.0"
}
android {
    namespace = "io.github.pablocollantes.releasethebee"
    compileSdk = 35
    buildFeatures { buildConfig = true }
    defaultConfig {
        applicationId = "dev.lukesteuber.freebee.compactfixture"
        minSdk = 33
        targetSdk = 35
        versionCode = 1
        versionName = "synthetic-1"
        val patchHash = MessageDigest.getInstance("SHA-256")
            .digest(file("../../patches/release-the-bee/freebee-debug-bridge.patch").readBytes())
            .joinToString("") { "%02x".format(it) }
        buildConfigField("String", "PATCH_SHA256", "\"$patchHash\"")
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    sourceSets.getByName("main") {
        val source = "../../private/worktrees/rtb/android/app/src/main"
        java.srcDir(layout.buildDirectory.dir("production-ui"))
        res.srcDir("$source/res")
        manifest.srcFile(layout.buildDirectory.file("fixture-manifest/AndroidManifest.xml"))
    }
}

val stageProductionUi by tasks.registering(Sync::class) {
    from("../../private/worktrees/rtb/android/app/src/main/kotlin") {
        include("**/Ui.kt", "**/CollectorStatusCard.kt", "**/BatteryView.kt")
    }
    into(layout.buildDirectory.dir("production-ui"))
}
tasks.named("preBuild") { dependsOn(stageProductionUi) }

val stageFixtureManifest by tasks.registering(Copy::class) {
    from("manifest.template") { rename { "AndroidManifest.xml" } }
    into(layout.buildDirectory.dir("fixture-manifest"))
}
tasks.named("preBuild") { dependsOn(stageFixtureManifest) }
