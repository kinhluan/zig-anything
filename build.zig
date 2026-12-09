const std = @import("std");

pub fn build(b: *std.Build) void {
    const target = b.standardTargetOptions(.{});
    const optimize = b.standardOptimizeOption(.{});

    // Runtime support module for ports: `@import("za")`.
    const za = b.addModule("za", .{
        .root_source_file = b.path("src/za.zig"),
        .target = target,
        .optimize = optimize,
    });

    const za_tests = b.addTest(.{ .root_module = za });
    const test_step = b.step("test", "Run the Zig core's unit tests");
    test_step.dependOn(&b.addRunArtifact(za_tests).step);
}
