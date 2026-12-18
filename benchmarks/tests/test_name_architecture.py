from django.test import SimpleTestCase

from benchmarks.model_metadata.name_architecture import architecture_for_name


def key(name, domain='vision'):
    architecture = architecture_for_name(name, domain)
    return architecture.key if architecture else None


class NameArchitectureTests(SimpleTestCase):
    def test_each_family(self):
        cases = {
            'alexnet_training_seed_01': ('alexnet', 'AlexNet'),
            'resnet50_st_wzc_seed1': ('resnet50', 'ResNet-50'),
            'resnet-50-robust': ('resnet50', 'ResNet-50'),
            'Hojin_Jang_ResNet50_Standard': ('resnet50', 'ResNet-50'),
            'r101_eBarlow_Vanilla_1': ('resnet101', 'ResNet-101'),
            'resnet_152_v1': ('resnet152', 'ResNet-152'),
            'wide_resnet50_2': ('wideresnet502', 'Wide ResNet-50-2'),
            'resnext101_32x8d_wsl': ('resnext10132x8d', 'ResNeXt-101 32x8d'),
            'Res2Net50_26w_4s': ('res2net50', 'Res2Net-50'),
            'voneresnet-50-robust': ('voneresnet50', 'VOneNet (ResNet-50)'),
            'vonealexnet': ('vonealexnet', 'VOneNet (AlexNet)'),
            'VOneCORnet-S': ('vonecornets', 'VOneNet (CORnet-S)'),
            'CORnet-S': ('cornets', 'CORnet-S'),
            'cornet_z': ('cornetz', 'CORnet-Z'),
            'CORnet-RT': ('cornetrt', 'CORnet-RT'),
            'compact_vgg19_IT': ('vgg19', 'VGG-19'),
            'vgg_16_bn': ('vgg16bn', 'VGG-16-BN'),
            'densenet-169': ('densenet169', 'DenseNet-169'),
            'convnext_tiny_imagenet1k_HAND': ('convnexttiny', 'ConvNeXt-Tiny'),
            'convnext_xxlarge_clip': ('convnextxxlarge', 'ConvNeXt-XXLarge'),
            'convnextv2-tiny': ('convnextv2tiny', 'ConvNeXt V2-Tiny'),
            'efficientnet_b0_imagenet_full': ('efficientnetb0', 'EfficientNet-B0'),
            'effnetb1_272x240': ('efficientnetb1', 'EfficientNet-B1'),
            'inception_v3': ('inceptionv3', 'Inception v3'),
            'mobilenet_v2_1_0_224': ('mobilenetv2x1.0', 'MobileNet V2 1.0'),
            'mobilenet_v3_large': ('mobilenetv3large', 'MobileNet V3-Large'),
            'vit_large_patch14_clip_224:openai_ft_in1k': ('vitl14', 'ViT-L/14'),
            'ViT_L_32_imagenet1k': ('vitl32', 'ViT-L/32'),
            'vitb14_dinov2_imagenet1k': ('vitb14', 'ViT-B/14'),
            'dinov2_vitg14_lc': ('vitg14', 'ViT-g/14'),
            'deit_small_imagenet_full_seed-0': ('deitsmall', 'DeiT-S'),
            'deit3_base_patch16_224_fb_in1k': ('deit3base', 'DeiT III-B'),
            'swin_small_patch4_window7_224:ms_in22k_ft_in1k': ('swinsmall', 'Swin-S'),
            'omnivore_swinB': ('swinbase', 'Swin-B'),
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(tuple(architecture_for_name(name)), expected)

    def test_size_and_family_separate_keys(self):
        for first, second in [('resnet50', 'resnet101'), ('resnet18_fair', 'resnet34_fair'),
                              ('wide_resnet50_2', 'resnet50'), ('resnext101_32x8d', 'resnet101'),
                              ('res2net50_26w_4s', 'resnet50'), ('voneresnet-50', 'resnet50'),
                              ('voneresnet_50_1', 'resnet50_1'), ('resnext101_32x8d', 'resnext101_32x48d'),
                              ('vgg16', 'vgg16_bn'), ('vgg16', 'vgg19'), ('convnext_tiny', 'convnext_small'),
                              ('convnextv2_tiny', 'convnext_tiny'), ('vit_base_patch16', 'vit_base_patch32'),
                              ('vit_base_patch16', 'vit_large_patch16'), ('deit_base', 'deit3_base'),
                              ('cornet_s', 'cornet_z'), ('efficientnet_b0', 'efficientnet_b1'),
                              ('mobilenet_v2_1_0_224', 'mobilenet_v2_0_5_224')]:
            with self.subTest(first=first, second=second):
                self.assertIsNotNone(key(first))
                self.assertNotEqual(key(first), key(second))

    def test_unknown_and_doubtful_names_give_no_answer(self):
        for name in ('CE-Barlow_lmda_01', 'eMMCR_Vanilla', 'pixels', 'hmax', 'ReAlnet01',
                     'evresnet_50_1', 'artResNet18_1', 'BiT-S-R50x1', 'antialiased-r50',
                     'seresnext50_32x4d', 'deepeisnn_imagenet_resnet18_full', 'vonegrcnn_47e',
                     'VideoSwin-B', 'mobilevit_small', 'vit_huge_clip336_laion', 'r3d_18',
                     'vit_tiny_r_s16_p8_384:augreg_in21k_ft_in1k', 'SeLaVi-VGG-Sound',
                     'sam_test_resnet', 'resnet_SIN_IN_FT_IN', 'resnet501', '', None):
            with self.subTest(name=name):
                self.assertIsNone(architecture_for_name(name))

    def test_other_domain_gives_no_answer(self):
        for domain in ('language', 'Language', '', None):
            with self.subTest(domain=domain):
                self.assertIsNone(architecture_for_name('resnet50', domain))
        self.assertEqual(key('resnet50', ' Vision '), 'resnet50')

    def test_keys_compare_with_normalized_parent_names(self):
        from benchmarks.model_metadata.repository import _parent_name_key
        for parent, name in [('ResNet-50', 'resnet50_tutorial'), ('AlexNet', 'alexnet_fov4'),
                             ('CORnet-S', 'CORnet-S'), ('ResNet-18', 'resnet18_random'),
                             ('VGG-19', 'compact_vgg19_V4'), ('Res2Net-50', 'Res2Net50_26w_4s'),
                             ('vit-h-14', 'vith14_supervised_linhead')]:
            with self.subTest(parent=parent):
                self.assertEqual(_parent_name_key(parent), key(name))
