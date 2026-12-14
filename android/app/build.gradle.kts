import java.util.Base64

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

// One version for every platform: read it from the Python package.
val repo: File = rootProject.projectDir.parentFile
val o3inVersion: String = Regex("""__version__ = "([^"]+)"""")
    .find(repo.resolve("o3in/__init__.py").readText())!!.groupValues[1]
val versionParts = o3inVersion.split(".").map { it.toInt() } + listOf(0, 0)

// Release signing comes from the environment (CI secrets); without it, the debug key is used.
val keystoreB64: String? = System.getenv("ANDROID_KEYSTORE")?.takeIf { it.isNotBlank() }

android {
    namespace = "org.o3in.android"
    compileSdk = 35

    defaultConfig {
        applicationId = "org.o3in.android"
        minSdk = 29 // Android 10: saving to Downloads needs no storage permission
        targetSdk = 35
        versionName = o3inVersion
        versionCode = versionParts[0] * 10000 + versionParts[1] * 100 + versionParts[2]
        ndk { abiFilters += listOf("arm64-v8a") } // nearly every phone today; keeps the app small
    }

    signingConfigs {
        if (keystoreB64 != null) {
            create("release") {
                val file = layout.buildDirectory.file("release.keystore").get().asFile
                file.parentFile.mkdirs()
                file.writeBytes(Base64.getDecoder().decode(keystoreB64.replace("\\s".toRegex(), "")))
                storeFile = file
                storePassword = System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ANDROID_KEY_PASSWORD") ?: System.getenv("ANDROID_KEYSTORE_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true }
    testOptions { unitTests.isReturnDefaultValues = true }
    packaging { resources { excludes += "/META-INF/**" } }
}

dependencies {
    val compose = platform("androidx.compose:compose-bom:2024.12.01")
    implementation(compose)
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")
    testImplementation("junit:junit:4.13.2")
}

// O3in's Python package, without the desktop-only parts (window, web page, desktop updater,
// auto framing and captions).
val pythonSrc = layout.buildDirectory.dir("python-src")
val syncO3in by tasks.registering(Sync::class) {
    from(repo.resolve("o3in")) {
        exclude("web/**", "models/**", "app.py", "update.py", "cli.py", "reframe.py", "captions.py", "**/__pycache__/**", "**/*.pyc")
        into("o3in")
    }
    into(pythonSrc)
}
tasks.named("preBuild") { dependsOn(syncO3in) }
tasks.matching { it.name.contains("Python") }.configureEach { dependsOn(syncO3in) }

chaquopy {
    defaultConfig {
        version = "3.12"
        System.getenv("CHAQUOPY_BUILD_PYTHON")?.let { buildPython(it) }
        pip {
            // Only what the engine needs; no extras with native code, to keep the app small.
            install("yt-dlp")
            install("gallery-dl")
        }
        pyc { src = true; pip = true }
    }
    sourceSets {
        getByName("main") { srcDir(pythonSrc) }
    }
}
