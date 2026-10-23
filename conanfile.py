from conan import ConanFile
from conan.tools.cmake import CMake, cmake_layout


class SnoopdocConan(ConanFile):
    name = "snoopdoc"
    settings = "os", "compiler", "build_type", "arch"
    generators = "CMakeToolchain", "CMakeDeps"

    def layout(self):
        cmake_layout(self)

    def requirements(self):
        # Not in ConanCenter: the recipe lives in recipes/ and the build backend exports it
        self.requires("cmark-gfm/0.29.0.gfm.13")
        self.requires("nanobind/3.1.0")

    def build(self):
        cmake = CMake(self)
        cmake.configure()
        cmake.build()

    def package(self):
        cmake = CMake(self)
        cmake.install()
