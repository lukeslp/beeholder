plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}
android {
    namespace = "com.lukesteuber.beeholder"
    compileSdk = 36
    defaultConfig {
        // Compatible upgrade preserves UID, non-exportable Keystore keys and provisioning.
        applicationId = "io.github.pablocollantes.releasethebee"
        minSdk = 33
        targetSdk = 36
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        versionCode = 35
        versionName = "0.7.2-beeholder.1"
    }
    signingConfigs {
        providers.gradleProperty("beeholderSigningStore").orNull?.let { path ->
            getByName("debug") {
                storeFile = file(path)
                storePassword = providers.environmentVariable("BEEHOLDER_STORE_PASSWORD").get()
                keyAlias = providers.environmentVariable("BEEHOLDER_KEY_ALIAS").get()
                keyPassword = providers.environmentVariable("BEEHOLDER_KEY_PASSWORD").get()
            }
        }
    }
    buildTypes { getByName("release") { isMinifyEnabled = false } }
    buildFeatures { compose = true; buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
dependencies {
    implementation(project(":collector-core"))
    implementation(platform("androidx.compose:compose-bom:2025.10.01"))
    implementation("androidx.activity:activity-compose:1.11.0")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.4")
    implementation("androidx.media3:media3-exoplayer:1.8.1")
    implementation("androidx.media3:media3-session:1.8.1")
    androidTestImplementation(platform("androidx.compose:compose-bom:2025.10.01"))
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    androidTestImplementation("androidx.test:runner:1.7.0")
    // API36.1 removed the InputManager reflection used by the older test driver.
    androidTestImplementation("androidx.test.espresso:espresso-core:3.7.0")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
}

dependencyLocking { lockAllConfigurations() }
