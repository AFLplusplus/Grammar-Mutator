# The mruby build configuration of the coverage builds (see doc/coverage.md).
# It is the default configuration of mruby 4.0.0 (build_config/default.rb),
# which the campaign build and the status harness use, with two changes:
#
# - COV_GEMS_OFF is a list of gems that the build leaves out. The proof file
#   campaign/coverage/proofs/mruby.txt gives them (--without-gem=NAME). For
#   each gem, the build writes the line "--without-gem=NAME" to its log. A
#   gem that is not in the build is an error.
# - The library is a thin archive. Its members have their full paths, so
#   the linker output names the folder of each object. Two gems can have a
#   source file with the same name.
MRuby::Build.new do |conf|
  conf.toolchain
  conf.gembox 'default'
  conf.enable_bintest
  conf.enable_test
  conf.archiver.archive_options = 'rcsT %{outfile} %{objs}'
  gems = conf.gems.instance_variable_get(:@ary)
  ENV.fetch('COV_GEMS_OFF', '').split.each do |name|
    raise "the build has no gem #{name}" unless gems.any? { |gem| File.basename(gem.dir) == name }
    gems.reject! { |gem| File.basename(gem.dir) == name }
    puts "--without-gem=#{name}"
  end
end
