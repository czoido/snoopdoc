import os

from conan import ConanFile
from conan.tools.cmake import CMake, CMakeToolchain, cmake_layout
from conan.tools.files import copy, get, rmdir
from conan.tools.microsoft import is_msvc

required_conan_version = ">=2.4"


class CmarkGfmConan(ConanFile):
    name = "cmark-gfm"
    description = "GitHub's fork of cmark, the CommonMark reference implementation, with GitHub Flavored Markdown extensions"
    license = "BSD-2-Clause"
    url = "https://github.com/conan-io/conan-center-index"
    homepage = "https://github.com/github/cmark-gfm"
    topics = ("markdown", "commonmark", "gfm", "parser", "html")
    package_type = "library"
    settings = "os", "arch", "compiler", "build_type"
    options = {
        "shared": [True, False],
        "fPIC": [True, False],
    }
    default_options = {
        "shared": False,
        "fPIC": True,
    }
    implements = ["auto_shared_fpic"]
    languages = "C"

    def layout(self):
        cmake_layout(self, src_folder="src")

    def source(self):
        get(self, **self.conan_data["sources"][self.version], strip_root=True)

    def generate(self):
        tc = CMakeToolchain(self)
        tc.cache_variables["CMARK_TESTS"] = False
        tc.cache_variables["CMARK_SHARED"] = self.options.shared
        tc.cache_variables["CMARK_STATIC"] = not self.options.shared
        # Upstream declares cmake_minimum_required(VERSION 3.0), which CMake 4 rejects
        tc.cache_variables["CMAKE_POLICY_VERSION_MINIMUM"] = "3.5"
        tc.generate()

    def build(self):
        cmake = CMake(self)
        cmake.configure()
        cmake.build()

    def package(self):
        copy(self, "COPYING", self.source_folder, os.path.join(self.package_folder, "licenses"))
        cmake = CMake(self)
        cmake.install()
        rmdir(self, os.path.join(self.package_folder, "lib", "cmake"))
        rmdir(self, os.path.join(self.package_folder, "lib", "cmake-gfm-extensions"))
        rmdir(self, os.path.join(self.package_folder, "lib", "pkgconfig"))
        rmdir(self, os.path.join(self.package_folder, "share"))

    def package_info(self):
        # MSVC static builds get a suffix so they don't clash with the import libraries
        suffix = "_static" if is_msvc(self) and not self.options.shared else ""
        self.cpp_info.set_property("cmake_file_name", "cmark-gfm")

        core = self.cpp_info.components["core"]
        core.set_property("cmake_target_name", "cmark-gfm::cmark-gfm")
        core.set_property("pkg_config_name", "libcmark-gfm")
        core.libs = [f"cmark-gfm{suffix}"]

        extensions = self.cpp_info.components["extensions"]
        extensions.set_property("cmake_target_name", "cmark-gfm::cmark-gfm-extensions")
        extensions.set_property("pkg_config_name", "libcmark-gfm-extensions")
        extensions.libs = [f"cmark-gfm-extensions{suffix}"]
        extensions.requires = ["core"]

        # The global target and pkg-config file must cover all components, and the extensions
        # one already does. A separate global name would collide with cmark-gfm::cmark-gfm.
        self.cpp_info.set_property("cmake_target_name", "cmark-gfm::cmark-gfm-extensions")
        self.cpp_info.set_property("pkg_config_name", "libcmark-gfm-extensions")

        if not self.options.shared:
            # Read by the generated cmark-gfm_export.h, which the extension headers include too
            core.defines = ["CMARK_GFM_STATIC_DEFINE"]
