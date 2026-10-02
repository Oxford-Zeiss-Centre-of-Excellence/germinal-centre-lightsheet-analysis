# Parameter-UI probe: mimics the decorator style of ZEISS's Cellpose Python Segmenter example
# (str, int, float/negative param_range, bool, file-like str) but has NO heavy imports.
# If its parameters show up in arivis and ours don't, the problem is in our script; if neither
# shows up, it is the arivis install / interpreter. Never prints to stdout (arivis parses it).
import arivis_operation
import arivis_parameter


@arivis_parameter.add_arivis_parameters(Model_Name='cyto2',
                                        Input_channel=1,
                                        Diameter_in_um=3.,
                                        Flow_threshold=arivis_parameter.param_range(0.4, 0.01, 1),
                                        Cellprob_threshold=arivis_parameter.param_range(0, -6, 6),
                                        Fast_3D=True,
                                        Custom_model_path='C:/',
                                        Tile_Size=arivis_parameter.param_range(4096, 1024, 65536))
@arivis_parameter.add_param_description(Model_Name='Choose from {cyto, cyto2, nuclei}',
                                        Input_channel="Main prediction channel",
                                        Diameter_in_um='Estimated diameter in microns (0:auto estimation)',
                                        Flow_threshold='Consistency with model (0...1)',
                                        Cellprob_threshold='Mask inclusion threshold (-6...+6)',
                                        Fast_3D='Analyse slices separately',
                                        Custom_model_path='Model path including the file name',
                                        Tile_Size="Max tile size (XY - pixels)")
def main(Model_Name, Input_channel, Diameter_in_um, Flow_threshold, Cellprob_threshold, Fast_3D,
         Custom_model_path, Tile_Size):
    context = arivis_operation.Operation.get_context()
    context.notify_progress(100.0)
