plugins {
    id("com.android.application") version "9.0.1"
}

android {
    namespace = "org.amadeus.preview"
    compileSdk = 36
    ndkVersion = "28.2.13676358"
    defaultConfig {
        applicationId = "org.amadeus.preview"
        minSdk = 30
        targetSdk = 36
        versionCode = 1
        versionName = "0.1-preview"
        ndk { abiFilters += "arm64-v8a" }
    }
    sourceSets["main"].java.srcDir("../motion/src/main/java")
    sourceSets["main"].assets.srcDir("../private/voice")
    externalNativeBuild {
        cmake {
            path = file("../../../native/performance/CMakeLists.txt")
            version = "3.22.1"
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
